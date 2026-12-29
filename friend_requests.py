"""Friend requests by exact username (migration 019). A Flask Blueprint; app.py switches it on with friend_requests.init_app.

Routes (all JSON, all need login):
  GET    /friend-requests                requests to me, the ones I sent, and who I blocked
  GET    /friend-requests/count          {"incoming": n}, for the small number in the menu
  POST   /friend-requests                {"username"}: ask someone (both asked each other = friends at once)
  POST   /friend-requests/<id>/accept    | /decline | /block     (only the person it was sent to)
  POST   /friend-requests/<id>/cancel                            (only the person who sent it)
  DELETE /friend-blocks/<user_id>        unblock

Rules that matter:
- The sender is never told about "No thanks" or a block. The answer to Send, and the list of sent requests, look the
  same in every case: a request is listed for LIST_DAYS days, then drops off, answered or not.
- Every change to a pair of people first locks both of their users rows (lowest id first), so two clicks at the same
  moment happen one after the other.
- Only usernames leave here: no email, nothing about cards.
"""
from datetime import timedelta

from flask import Blueprint, request
from flask_login import current_user, login_required

import friends
from timeutil import utc_iso

bp = Blueprint("friend_requests", __name__)
ctx = {}
LIST_DAYS = 30           # a request is listed (and can be accepted) for this long
NO_AGAIN_DAYS = 30       # after "No thanks", the same sender cannot reach that person for this long
PER_HOUR, PER_DAY = 10, 30
MAX_OPEN = 20

UNKNOWN = "No one has that username. Check the spelling."


def init_app(app, *, db_config, server_error):
    ctx.update(db_config=db_config, server_error=server_error)
    app.register_blueprint(bp)


def tables_ready(cur):
    cur.execute("""SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE()
                   AND table_name IN ('friendships', 'friend_requests', 'friend_blocks', 'friend_request_sends')""")
    return cur.fetchone()["n"] == 4


def forget_pair(cur, a, b):
    """The two are friends now, or just stopped being friends: no old request between them may show up again."""
    cur.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'friend_requests'")
    if cur.fetchone()["n"]:
        cur.execute("DELETE FROM friend_requests WHERE (from_user = %s AND to_user = %s) OR (from_user = %s AND to_user = %s)",
                    (a, b, b, a))


def lock_people(cur, *ids):
    """Hold these users rows until commit. Always the lowest id first, so two requests can't wait on each other."""
    for uid in sorted(set(ids)):
        cur.execute("SELECT id FROM users WHERE id = %s FOR UPDATE", (uid,))
        cur.fetchall()


def blocked(cur, blocker, other):
    cur.execute("SELECT 1 AS x FROM friend_blocks WHERE blocker_id = %s AND blocked_id = %s", (blocker, other))
    return cur.fetchone() is not None


def request_row(cur, sender, to):
    cur.execute("SELECT id, state, created_at, declined_at FROM friend_requests WHERE from_user = %s AND to_user = %s", (sender, to))
    return cur.fetchone()


def listed(row, now):
    """Is this still in the sender's list? Declined ones are, so that the sender can't tell."""
    return bool(row) and row["state"] != "cancelled" and row["created_at"] > now - timedelta(days=LIST_DAYS)


def make_friends(cur, a, b):
    low, high = friends.pair(a, b)
    cur.execute("INSERT IGNORE INTO friendships (user_low, user_high, created_at) VALUES (%s, %s, UTC_TIMESTAMP())", (low, high))
    forget_pair(cur, a, b)


def run(name, work):
    """One request: connect, check the tables exist, do the work, and commit only if it finished."""
    conn = friends.mysql.connector.connect(**ctx["db_config"])
    try:
        cur = conn.cursor(dictionary=True)
        # Only rows are locked, not the gaps between them: otherwise two people sending at the same moment can deadlock
        cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED")
        ready = tables_ready(cur)
        conn.commit()                       # so the next reads see what others committed while we waited for a lock
        if not ready:
            if request.method == "GET":
                return {"available": False, "incoming": [] if not name.endswith("count") else 0, "outgoing": [], "blocked": []}
            return {"error": "Adding by username isn't available yet."}, 503
        result = work(conn, cur, current_user.id, friends.utcnow())
        conn.commit()
        return result
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"](name)}, 500
    finally:
        conn.close()


# ---------------------------------------------------------------- reading
INCOMING = """FROM friend_requests r JOIN users u ON u.id = r.from_user
    WHERE r.to_user = %s AND r.state = 'open' AND r.created_at > %s
    AND NOT EXISTS (SELECT 1 FROM friend_blocks b WHERE b.blocker_id = r.to_user AND b.blocked_id = r.from_user)"""


@bp.route("/friend-requests", methods=["GET"])
@login_required
def list_requests():
    def work(conn, cur, me, now):
        since = now - timedelta(days=LIST_DAYS)
        cur.execute(f"SELECT r.id, u.username, r.created_at {INCOMING} ORDER BY r.created_at DESC, r.id DESC", (me, since))
        incoming = [{"id": r["id"], "username": r["username"], "sent": utc_iso(r["created_at"])} for r in cur.fetchall()]
        cur.execute("SELECT r.id, u.username, r.created_at FROM friend_requests r JOIN users u ON u.id = r.to_user "
                    "WHERE r.from_user = %s AND r.state <> 'cancelled' AND r.created_at > %s ORDER BY r.created_at DESC, r.id DESC",
                    (me, since))
        outgoing = [{"id": r["id"], "username": r["username"], "sent": utc_iso(r["created_at"])} for r in cur.fetchall()]
        cur.execute("SELECT u.id, u.username FROM friend_blocks b JOIN users u ON u.id = b.blocked_id "
                    "WHERE b.blocker_id = %s ORDER BY u.username", (me,))
        return {"available": True, "incoming": incoming, "outgoing": outgoing, "blocked": cur.fetchall()}
    return run("friend_requests_list", work)


@bp.route("/friend-requests/count", methods=["GET"])
@login_required
def count_requests():
    def work(conn, cur, me, now):
        cur.execute(f"SELECT COUNT(*) AS n {INCOMING}", (me, now - timedelta(days=LIST_DAYS)))
        return {"incoming": cur.fetchone()["n"]}
    return run("friend_requests_count", work)


# ---------------------------------------------------------------- sending
def over_limit(conn, cur, me, now):
    """Count this press of Send (also a misspelled name, so names can't be tried one after another)."""
    lock_people(cur, me)
    cur.execute("DELETE FROM friend_request_sends WHERE user_id = %s AND sent_at <= %s", (me, now - timedelta(days=1)))
    cur.execute("SELECT COUNT(*) AS day, COALESCE(SUM(sent_at > %s), 0) AS hour FROM friend_request_sends WHERE user_id = %s",
                (now - timedelta(hours=1), me))
    used = cur.fetchone()
    over = used["day"] >= PER_DAY or used["hour"] >= PER_HOUR
    if not over:
        cur.execute("INSERT INTO friend_request_sends (user_id, sent_at) VALUES (%s, %s)", (me, now))
    conn.commit()
    return over


@bp.route("/friend-requests", methods=["POST"])
@login_required
def send_request():
    data = request.get_json(silent=True)
    name = data.get("username") if isinstance(data, dict) else None
    name = name.strip() if isinstance(name, str) else ""
    if not name:
        return {"error": "Type a username."}, 400

    def work(conn, cur, me, now):
        if over_limit(conn, cur, me, now):
            return {"error": "You've sent a lot of requests. Please try again later."}, 429
        # The same match as the login box: upper/lower case and accents don't matter
        other = None
        if len(name) <= 50:                                      # no username is longer
            cur.execute("SELECT id, username FROM users WHERE username = %s", (name,))
            other = cur.fetchone()
        conn.commit()
        if not other:
            return {"error": UNKNOWN}, 404
        them, username = other["id"], other["username"]
        if them == me:
            return {"error": "That's your own username."}, 400
        lock_people(cur, me, them)
        if friends.are_friends(cur, me, them):
            return {"error": f"You're already friends with {username}."}, 400
        if blocked(cur, me, them):
            return {"error": f"You blocked {username}. Unblock them below first."}, 400
        mine = request_row(cur, me, them)
        theirs = request_row(cur, them, me)
        if listed(theirs, now):                                   # we both asked: friends at once
            make_friends(cur, me, them)
            return {"success": True, "friends": True, "message": f"You and {username} are now friends."}
        if listed(mine, now):
            return {"error": f"You already sent {username} a request."}, 400
        cur.execute("SELECT COUNT(*) AS n FROM friend_requests WHERE from_user = %s AND state <> 'cancelled' AND created_at > %s",
                    (me, now - timedelta(days=LIST_DAYS)))
        if cur.fetchone()["n"] >= MAX_OPEN:
            return {"error": f"You have {MAX_OPEN} requests waiting. Cancel one first."}, 400
        # Turned down lately, or blocked: it is listed like any other request, but the other person never sees it
        refused = blocked(cur, them, me) or bool(mine and mine["declined_at"] and mine["declined_at"] > now - timedelta(days=NO_AGAIN_DAYS))
        cur.execute("INSERT INTO friend_requests (from_user, to_user, state, created_at) VALUES (%s, %s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE state = VALUES(state), created_at = VALUES(created_at)",
                    (me, them, "declined" if refused else "open", now))
        return {"success": True, "friends": False, "message": f"Request sent to {username}."}
    return run("friend_request_send", work)


# ---------------------------------------------------------------- answering
def on_request(name, request_id, mine_column, work):
    """Run `work(cur, me, row, now)` on a request where I am `mine_column`, with both people locked. A request that
    isn't mine, is gone, or was never there all get the same answer."""
    def wrapped(conn, cur, me, now):
        gone = ({"error": "That request isn't there any more."}, 404)
        cur.execute(f"SELECT from_user, to_user FROM friend_requests WHERE id = %s AND {mine_column} = %s", (request_id, me))
        who = cur.fetchone()
        conn.commit()
        if not who:
            return gone
        lock_people(cur, who["from_user"], who["to_user"])
        cur.execute("SELECT r.from_user, r.to_user, r.state, r.created_at, u.username AS sender FROM friend_requests r "
                    "JOIN users u ON u.id = r.from_user WHERE r.id = %s FOR UPDATE", (request_id,))
        row = cur.fetchone()                     # read again: it may have changed while we waited
        if not listed(row, now) or (mine_column == "to_user" and row["state"] != "open"):
            return gone
        return work(cur, me, row, now)
    return run(name, wrapped)


def say_no(cur, me, them, now):
    cur.execute("UPDATE friend_requests SET state = 'declined', declined_at = %s WHERE from_user = %s AND to_user = %s",
                (now, them, me))


@bp.route("/friend-requests/<int:request_id>/accept", methods=["POST"])
@login_required
def accept_request(request_id):
    def work(cur, me, row, now):
        make_friends(cur, me, row["from_user"])
        return {"success": True, "friend": row["sender"]}
    return on_request("friend_request_accept", request_id, "to_user", work)


@bp.route("/friend-requests/<int:request_id>/decline", methods=["POST"])
@login_required
def decline_request(request_id):
    def work(cur, me, row, now):
        say_no(cur, me, row["from_user"], now)
        return {"success": True}
    return on_request("friend_request_decline", request_id, "to_user", work)


@bp.route("/friend-requests/<int:request_id>/block", methods=["POST"])
@login_required
def block_sender(request_id):
    def work(cur, me, row, now):
        them = row["from_user"]
        cur.execute("INSERT IGNORE INTO friend_blocks (blocker_id, blocked_id, created_at) VALUES (%s, %s, %s)", (me, them, now))
        say_no(cur, me, them, now)
        cur.execute("UPDATE friend_requests SET state = 'cancelled' WHERE from_user = %s AND to_user = %s", (me, them))
        return {"success": True}
    return on_request("friend_request_block", request_id, "to_user", work)


@bp.route("/friend-requests/<int:request_id>/cancel", methods=["POST"])
@login_required
def cancel_request(request_id):
    def work(cur, me, row, now):
        cur.execute("UPDATE friend_requests SET state = 'cancelled' WHERE id = %s", (request_id,))
        return {"success": True}
    return on_request("friend_request_cancel", request_id, "from_user", work)


@bp.route("/friend-blocks/<int:user_id>", methods=["DELETE"])
@login_required
def unblock(user_id):
    def work(conn, cur, me, now):
        cur.execute("DELETE FROM friend_blocks WHERE blocker_id = %s AND blocked_id = %s", (me, user_id))
        return {"success": True} if cur.rowcount else ({"error": "That person isn't blocked."}, 404)
    return run("friend_unblock", work)
