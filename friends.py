"""Invite links and friends (migration 008). A Flask Blueprint, so app.py only needs one line to switch it on:

    import friends
    friends.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error,
                     value_sql=value_sql, value_item=value_item)

Routes (all JSON):
  GET  /invites                  my invite links (login)
  POST /invites                  make one: {"days": 1-30 (7), "max_uses": 1-20 (5)}; at most 5 active at a time
  POST /invites/<id>/revoke      turn one off
  GET  /invite/<token>           public: who invited you, and whether the link still works
  POST /invites/accept           {"token"}: become friends with the link's owner (login)
  GET  /friends                  my friends, what they share with me, and my own sharing choices (login)
  POST /friends/sharing          {"share_collection": bool, "share_watchlist": bool}
  DELETE /friends/<user_id>      remove a friend (both sides stop seeing each other)
  GET  /friends/<user_id>/collection and /watchlist   read-only, only if they're my friend AND chose to share it

Nothing here shows a price paid, an email address or anything a friend didn't choose to share. Without the tables
(migration not run) every route answers "not available yet" and nothing else in the app changes.
"""
import secrets
import json_input
from datetime import datetime, timedelta, timezone

import mysql.connector
from flask import Blueprint, current_app, request
from flask_login import current_user, login_required

from timeutil import utc_iso

bp = Blueprint("friends", __name__)
ctx = {}
MAX_ACTIVE_INVITES = 5


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)      # naive UTC, like the DATETIME columns

NOT_VALID = "This invite link isn't valid any more. It may have expired or been turned off."


LIMITS = {}   # view name -> rate limit, filled by @limited() below and applied in init_app


def init_app(app, *, db_config, limiter, server_error, value_sql, value_item):
    ctx.update(db_config=db_config, limiter=limiter, server_error=server_error, value_sql=value_sql, value_item=value_item)
    app.register_blueprint(bp)
    for name, rule in LIMITS.items():            # the limiter lives in app.py, so limits are attached here
        key = f"friends.{name}"
        app.view_functions[key] = limiter.limit(rule)(app.view_functions[key])


def limited(rule):
    def wrap(fn):
        LIMITS[fn.__name__] = rule
        return fn
    return wrap


def connect():
    return mysql.connector.connect(**ctx["db_config"])


def tables_ready(cursor):
    cursor.execute("""SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE()
                      AND table_name IN ('invite_links', 'friendships', 'friend_sharing')""")
    return cursor.fetchone()["n"] == 3


def not_ready():
    return {"error": "Friends isn't available yet."}, 503


def pair(a, b):
    return (a, b) if a < b else (b, a)


def are_friends(cursor, a, b):
    low, high = pair(a, b)
    cursor.execute("SELECT id FROM friendships WHERE user_low = %s AND user_high = %s", (low, high))
    return cursor.fetchone() is not None


def invite_state(row, now):
    if row["revoked_at"] is not None:
        return "off"
    if row["expires_at"] <= now:
        return "expired"
    if row["uses"] >= row["max_uses"]:
        return "used up"
    return "active"


# ---------------------------------------------------------------- invite links
@bp.route("/invites", methods=["GET"])
@login_required
def list_invites():
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        cur.execute("SELECT id, token, created_at, expires_at, revoked_at, uses, max_uses FROM invite_links "
                    "WHERE owner_id = %s ORDER BY id DESC LIMIT 50", (current_user.id,))
        now = utcnow()
        return {"invites": [{"id": r["id"], "token": r["token"], "state": invite_state(r, now),
                             "expires_at": utc_iso(r["expires_at"]), "uses": r["uses"], "max_uses": r["max_uses"]}
                            for r in cur.fetchall()]}
    except Exception:
        return {"error": ctx["server_error"]("list_invites")}, 500
    finally:
        conn.close()


@bp.route("/invites", methods=["POST"])
@login_required
@limited("10 per hour")
def create_invite():
    data = json_input.body()
    try:
        days, max_uses = int(data.get("days", 7)), int(data.get("max_uses", 5))
    except (TypeError, ValueError):
        return {"error": "Days and uses must be whole numbers."}, 400
    if not 1 <= days <= 30 or not 1 <= max_uses <= 20:
        return {"error": "Choose 1 to 30 days and 1 to 20 uses."}, 400
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        cur.execute("SELECT COUNT(*) AS n FROM invite_links WHERE owner_id = %s AND revoked_at IS NULL "
                    "AND expires_at > UTC_TIMESTAMP() AND uses < max_uses", (current_user.id,))
        if cur.fetchone()["n"] >= MAX_ACTIVE_INVITES:
            return {"error": f"You already have {MAX_ACTIVE_INVITES} active invite links. Turn one off first."}, 400
        now = utcnow()
        token = secrets.token_hex(16)
        cur.execute("INSERT INTO invite_links (owner_id, token, created_at, expires_at, max_uses) VALUES (%s, %s, %s, %s, %s)",
                    (current_user.id, token, now, now + timedelta(days=days), max_uses))
        conn.commit()
        return {"success": True, "token": token, "id": cur.lastrowid}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("create_invite")}, 500
    finally:
        conn.close()


@bp.route("/invites/<int:invite_id>/revoke", methods=["POST"])
@login_required
def revoke_invite(invite_id):
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        cur.execute("UPDATE invite_links SET revoked_at = UTC_TIMESTAMP() WHERE id = %s AND owner_id = %s AND revoked_at IS NULL",
                    (invite_id, current_user.id))
        conn.commit()
        if cur.rowcount == 0:
            return {"error": "Invite link not found."}, 404       # same answer for "not yours" and "doesn't exist"
        return {"success": True}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("revoke_invite")}, 500
    finally:
        conn.close()


@bp.route("/invite/<token>", methods=["GET"])
@limited("30 per minute")
def view_invite(token):
    """Public, so the signup page can say who invited you. Says nothing but a first name-like username."""
    if len(token) != 32 or not all(c in "0123456789abcdef" for c in token):
        return {"valid": False, "error": NOT_VALID}
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        cur.execute("SELECT i.expires_at, i.revoked_at, i.uses, i.max_uses, u.username FROM invite_links i "
                    "JOIN users u ON u.id = i.owner_id WHERE i.token = %s", (token,))
        row = cur.fetchone()
        if not row or invite_state(row, utcnow()) != "active":
            return {"valid": False, "error": NOT_VALID}
        return {"valid": True, "inviter": row["username"]}
    except Exception:
        return {"error": ctx["server_error"]("view_invite")}, 500
    finally:
        conn.close()


@bp.route("/invites/accept", methods=["POST"])
@login_required
@limited("20 per hour")
def accept_invite():
    token = str((json_input.body()).get("token") or "")
    if len(token) != 32:
        return {"error": NOT_VALID}, 400
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        cur.execute("SELECT i.id, i.owner_id, i.expires_at, i.revoked_at, i.uses, i.max_uses, u.username FROM invite_links i "
                    "JOIN users u ON u.id = i.owner_id WHERE i.token = %s", (token,))
        inv = cur.fetchone()
        if not inv:
            return {"error": NOT_VALID}, 400
        if inv["owner_id"] == current_user.id:
            return {"error": "That's your own invite link. Send it to a friend."}, 400
        if are_friends(cur, current_user.id, inv["owner_id"]):
            return {"success": True, "already": True, "friend": inv["username"]}   # nothing used up
        if invite_state(inv, utcnow()) != "active":
            return {"error": NOT_VALID}, 400
        # The use is claimed in the same statement that re-checks the limits, so two people can't both take the last one
        cur.execute("UPDATE invite_links SET uses = uses + 1 WHERE id = %s AND revoked_at IS NULL "
                    "AND expires_at > UTC_TIMESTAMP() AND uses < max_uses", (inv["id"],))
        if cur.rowcount != 1:
            conn.rollback()
            return {"error": NOT_VALID}, 400
        low, high = pair(current_user.id, inv["owner_id"])
        cur.execute("INSERT INTO friendships (user_low, user_high, invite_id, created_at) VALUES (%s, %s, %s, UTC_TIMESTAMP())",
                    (low, high, inv["id"]))
        import friend_requests
        friend_requests.forget_pair(cur, low, high)              # no request left waiting between two friends
        conn.commit()
        return {"success": True, "friend": inv["username"]}
    except mysql.connector.IntegrityError:
        conn.rollback()                                           # a double click: already friends
        return {"success": True, "already": True}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("accept_invite")}, 500
    finally:
        conn.close()


# ---------------------------------------------------------------- friends
@bp.route("/friends", methods=["GET"])
@login_required
def list_friends():
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"friends": [], "mine": {"share_collection": False, "share_watchlist": False}, "available": False}
        me = current_user.id
        cur.execute("""
            SELECT u.id, u.username, f.created_at, COALESCE(s.share_collection, 0) AS share_collection,
                   COALESCE(s.share_watchlist, 0) AS share_watchlist
            FROM friendships f
            JOIN users u ON u.id = IF(f.user_low = %s, f.user_high, f.user_low)
            LEFT JOIN friend_sharing s ON s.user_id = u.id
            WHERE f.user_low = %s OR f.user_high = %s ORDER BY u.username""", (me, me, me))
        friends = [{"id": r["id"], "username": r["username"], "since": utc_iso(r["created_at"]),
                    "shares_collection": bool(r["share_collection"]), "shares_watchlist": bool(r["share_watchlist"])}
                   for r in cur.fetchall()]
        cur.execute("SELECT share_collection, share_watchlist FROM friend_sharing WHERE user_id = %s", (me,))
        mine = cur.fetchone() or {"share_collection": 0, "share_watchlist": 0}
        return {"friends": friends, "available": True,
                "mine": {"share_collection": bool(mine["share_collection"]), "share_watchlist": bool(mine["share_watchlist"])}}
    except Exception:
        return {"error": ctx["server_error"]("list_friends")}, 500
    finally:
        conn.close()


@bp.route("/friends/sharing", methods=["POST"])
@login_required
@limited("60 per hour")
def set_sharing():
    data = json_input.body()
    if not all(isinstance(data.get(k), bool) for k in ("share_collection", "share_watchlist")):
        return {"error": "Send share_collection and share_watchlist as true or false."}, 400
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        cur.execute("INSERT INTO friend_sharing (user_id, share_collection, share_watchlist) VALUES (%s, %s, %s) "
                    "ON DUPLICATE KEY UPDATE share_collection = VALUES(share_collection), share_watchlist = VALUES(share_watchlist)",
                    (current_user.id, int(data["share_collection"]), int(data["share_watchlist"])))
        conn.commit()
        return {"success": True}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("set_sharing")}, 500
    finally:
        conn.close()


@bp.route("/friends/<int:user_id>", methods=["DELETE"])
@login_required
def remove_friend(user_id):
    low, high = pair(current_user.id, user_id)
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        cur.execute("DELETE FROM friendships WHERE user_low = %s AND user_high = %s", (low, high))
        removed = cur.rowcount
        if removed:
            import friend_trades
            friend_trades.close_offers_between(cur, low, high)       # open trade offers between the two end here (nothing moves)
            import friend_requests
            friend_requests.forget_pair(cur, low, high)
        conn.commit()
        if removed == 0:
            return {"error": "Friend not found."}, 404
        return {"success": True}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("remove_friend")}, 500
    finally:
        conn.close()


def friend_view(cursor, friend_id, flag):
    """The friend's username if they're my friend and share this (flag column), else None. Same answer for every 'no'."""
    if not tables_ready(cursor) or not are_friends(cursor, current_user.id, friend_id):
        return None
    cursor.execute(f"SELECT u.username, s.{flag} AS shared FROM users u LEFT JOIN friend_sharing s ON s.user_id = u.id WHERE u.id = %s",
                   (friend_id,))
    row = cursor.fetchone()
    return row["username"] if row and row["shared"] else None


@bp.route("/friends/<int:user_id>/collection", methods=["GET"])
@login_required
def friend_collection(user_id):
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        username = friend_view(cur, user_id, "share_collection")
        if username is None:
            return {"error": "Not available."}, 404
        cols, joins, honest = ctx["value_sql"](cur, "p.id", "c.card_condition")
        cur.execute(f"""
            SELECT c.id AS collection_id, c.quantity, c.card_condition, p.name, p.set_name, p.image_url, p.poketrace_id, {cols}
            FROM collection c JOIN products p ON c.product_id = p.id {joins}
            WHERE c.user_id = %s ORDER BY c.date_added DESC LIMIT 1000""", (user_id,))
        items = []
        for row in cur.fetchall():
            item = ctx["value_item"](row, honest)
            qty = item["quantity"] or 1
            items.append({"collection_id": item["collection_id"], "name": item["name"], "set_name": item["set_name"], "image_url": item["image_url"],
                          "poketrace_id": item["poketrace_id"], "quantity": qty,
                          "card_condition": item["card_condition"] or "NEAR_MINT",
                          "condition_sign": item.get("condition_sign"), "price_note": item.get("price_note"),
                          "current_price": item["current_price"], "price_source": item.get("price_source"),
                          "total_value": None if item["current_price"] is None else item["current_price"] * qty})
        return {"username": username, "items": items,
                "total_value": round(sum(i["total_value"] or 0 for i in items), 2),
                "no_price_count": sum(1 for i in items if i["current_price"] is None)}
    except Exception:
        return {"error": ctx["server_error"]("friend_collection")}, 500
    finally:
        conn.close()


@bp.route("/friends/<int:user_id>/watchlist", methods=["GET"])
@login_required
def friend_watchlist(user_id):
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        username = friend_view(cur, user_id, "share_watchlist")
        if username is None:
            return {"error": "Not available."}, 404
        cur.execute("""
            SELECT p.name, p.set_name, p.image_url, p.poketrace_id,
                   (SELECT price FROM price_history WHERE product_id = p.id ORDER BY recorded_at DESC LIMIT 1) AS latest_price
            FROM products p WHERE p.user_id = %s AND p.on_watchlist = 1 ORDER BY p.created_at DESC LIMIT 1000""", (user_id,))
        cards = [{"name": r["name"], "set_name": r["set_name"], "image_url": r["image_url"], "poketrace_id": r["poketrace_id"],
                  "latest_price": float(r["latest_price"]) if r["latest_price"] is not None else None} for r in cur.fetchall()]
        return {"username": username, "cards": cards}
    except Exception:
        return {"error": ctx["server_error"]("friend_watchlist")}, 500
    finally:
        conn.close()
