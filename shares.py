"""Share links (migration 009): limits, collection and/or watchlist, live view, who-opened-it tracking.
A Flask Blueprint; app.py only needs:

    import shares
    shares.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error, value_sql=value_sql,
                    value_item=value_item, paid_nullable=paid_nullable, known_paid=known_paid)

Routes (same paths the old share feature used, so the rest of the app keeps working):
  POST /create-share        login. {label, expires: "never"|"1d"|"7d"|"30d"|"custom", days (custom, 1-365),
                            max_viewers (1-1000 or null), include_collection, include_watchlist, show_paid}
  GET  /my-shares           login. My links with views, viewers, guests, first/last opened, state
  POST /revoke-share/<id>   login
  GET  /share-viewers/<id>  login (owner). Logged-in viewers by username, plus a guest count
  GET  /shared/<token>      PUBLIC. The live page data. ?poll=1 refreshes without counting a new view

Rules: tokens are 32 random bytes (unguessable); "price paid" is never sent unless the owner ticked
show_paid; a revoked, expired or full link answers {"inactive": true, "error": ...} so the page can say
"This link is no longer active" without telling which reason applies to anyone but the owner.
Before migration 009 everything still works the old way (collection only, login needed, no limits).
"""
import hashlib
import json_input
import secrets
from datetime import datetime, timedelta, timezone

import mysql.connector
from flask import Blueprint, current_app, request
from flask_login import current_user, login_required

bp = Blueprint("shares", __name__)
ctx = {}
LIMITS = {}
INACTIVE = "This link is no longer active."
EXPIRY_DAYS = {"1d": 1, "7d": 7, "30d": 30}


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)      # naive UTC, like the DATETIME columns


def limited(rule):
    def wrap(fn):
        LIMITS[fn.__name__] = rule
        return fn
    return wrap


def init_app(app, *, db_config, limiter, server_error, value_sql, value_item, paid_nullable, known_paid):
    ctx.update(db_config=db_config, server_error=server_error, value_sql=value_sql, value_item=value_item,
               paid_nullable=paid_nullable, known_paid=known_paid)
    app.register_blueprint(bp)
    for name, rule in LIMITS.items():
        key = f"shares.{name}"
        app.view_functions[key] = limiter.limit(rule)(app.view_functions[key])


def connect():
    return mysql.connector.connect(**ctx["db_config"])


def upgraded(cursor):
    """True once migration 009 has run (share_links.max_viewers exists)."""
    cursor.execute("""SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_schema = DATABASE()
                      AND table_name = 'share_links' AND column_name = 'max_viewers'""")
    return cursor.fetchone()["n"] == 1


def link_state(link, now):
    """'active' | 'off' | 'expired' (for the owner's list)."""
    if not link["active"]:
        return "off"
    if link["expires_at"] is not None and link["expires_at"] < now:
        return "expired"
    return "active"


def iso(dt):
    """A time for the browser. The database stores UTC without a zone, so say "Z", or a browser reads it as local time (a 7-day link showed 173 hours in US Eastern)."""
    if not dt:
        return None
    text = dt.isoformat()
    return text if dt.tzinfo or text.endswith("Z") else text + "Z"


def guest_hash(link_id):
    """Salted hash of IP + browser, different for every link: counts guests without identifying them."""
    ip = request.headers.get("CF-Connecting-IP") or request.remote_addr or ""
    raw = f"{current_app.secret_key}|{link_id}|{ip}|{request.headers.get('User-Agent', '')}"
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


# ---------------------------------------------------------------- the owner's side
@bp.route("/create-share", methods=["POST"])
@login_required
@limited("30 per hour")
def create_share():
    data = json_input.body()
    label = json_input.text(data, "label", strip=True)[:100] or None
    now = utcnow()
    expires = data.get("expires", "7d")
    if expires == "never":
        expires_at = None
    elif expires in EXPIRY_DAYS:
        expires_at = now + timedelta(days=EXPIRY_DAYS[expires])
    elif expires == "custom":
        try:
            days = int(data.get("days"))
        except (TypeError, ValueError):
            return {"success": False, "error": "Enter the number of days (1 to 365)."}, 400
        if not 1 <= days <= 365:
            return {"success": False, "error": "Choose 1 to 365 days."}, 400
        expires_at = now + timedelta(days=days)
    else:
        return {"success": False, "error": "Choose when the link should stop working."}, 400

    max_viewers = data.get("max_viewers")
    if max_viewers in ("", None):
        max_viewers = None
    else:
        try:
            max_viewers = int(max_viewers)
        except (TypeError, ValueError):
            return {"success": False, "error": "The viewer limit must be a whole number."}, 400
        if not 1 <= max_viewers <= 1000:
            return {"success": False, "error": "Choose a viewer limit between 1 and 1000, or no limit."}, 400

    coll, watch = bool(data.get("include_collection", True)), bool(data.get("include_watchlist", False))
    if not (coll or watch):
        return {"success": False, "error": "Pick at least one thing to share: your collection or your watchlist."}, 400
    show_paid = bool(data.get("show_paid", False)) and coll

    token = secrets.token_urlsafe(32)
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if upgraded(cur):
            cur.execute("""INSERT INTO share_links (token, owner_id, label, expires_at, include_collection, include_watchlist,
                           include_trades, show_paid, max_viewers) VALUES (%s, %s, %s, %s, %s, %s, 0, %s, %s)""",
                        (token, current_user.id, label, expires_at, int(coll), int(watch), int(show_paid), max_viewers))
        else:
            cur.execute("INSERT INTO share_links (token, owner_id, label, expires_at) VALUES (%s, %s, %s, %s)",
                        (token, current_user.id, label, expires_at))
        conn.commit()
        return {"success": True, "token": token}
    except Exception:
        conn.rollback()
        return {"success": False, "error": ctx["server_error"]("create_share")}, 500
    finally:
        conn.close()


@bp.route("/my-shares")
@login_required
def my_shares():
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        new = upgraded(cur)
        cur.execute("SELECT * FROM share_links WHERE owner_id = %s ORDER BY created_at DESC LIMIT 200", (current_user.id,))
        links = cur.fetchall()
        stats = {}
        if links and new:
            marks = ",".join(["%s"] * len(links))
            ids = [l["id"] for l in links]
            cur.execute(f"""SELECT share_link_id AS id, COUNT(*) AS people, COALESCE(SUM(views), 0) AS views,
                            MIN(first_opened) AS first, MAX(COALESCE(last_opened, first_opened)) AS last
                            FROM share_access WHERE share_link_id IN ({marks}) GROUP BY share_link_id""", ids)
            for r in cur.fetchall():
                stats[r["id"]] = {"people": r["people"], "views": int(r["views"]), "first": r["first"], "last": r["last"],
                                  "guests": 0, "guest_views": 0}
            cur.execute(f"""SELECT share_link_id AS id, COUNT(*) AS guests, COALESCE(SUM(views), 0) AS views,
                            MIN(first_opened) AS first, MAX(last_opened) AS last
                            FROM share_guests WHERE share_link_id IN ({marks}) GROUP BY share_link_id""", ids)
            for r in cur.fetchall():
                s = stats.setdefault(r["id"], {"people": 0, "views": 0, "first": None, "last": None, "guests": 0, "guest_views": 0})
                s["guests"], s["guest_views"] = r["guests"], int(r["views"])
                s["first"] = min([d for d in (s["first"], r["first"]) if d], default=None)
                s["last"] = max([d for d in (s["last"], r["last"]) if d], default=None)
        now, out = utcnow(), []
        for l in links:
            s = stats.get(l["id"], {"people": 0, "views": 0, "first": None, "last": None, "guests": 0, "guest_views": 0})
            out.append({
                "id": l["id"], "token": l["token"], "label": l["label"], "state": link_state(l, now),
                "active": link_state(l, now) == "active", "expires_at": iso(l["expires_at"]), "created_at": iso(l["created_at"]),
                "include_collection": bool(l.get("include_collection", 1)), "include_watchlist": bool(l.get("include_watchlist", 0)),
                "show_paid": bool(l.get("show_paid", 0)), "max_viewers": l.get("max_viewers"),
                "viewers": s["people"] + s["guests"], "people": s["people"], "guests": s["guests"],
                "views": s["views"] + s["guest_views"], "first_opened": iso(s["first"]), "last_opened": iso(s["last"]),
            })
        return {"shares": out}
    except Exception:
        return {"error": ctx["server_error"]("my_shares")}, 500
    finally:
        conn.close()


@bp.route("/revoke-share/<int:share_id>", methods=["POST"])
@login_required
def revoke_share(share_id):
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("UPDATE share_links SET active = 0 WHERE id = %s AND owner_id = %s", (share_id, current_user.id))
        conn.commit()
        if cur.rowcount == 0:
            cur.execute("SELECT id FROM share_links WHERE id = %s AND owner_id = %s", (share_id, current_user.id))
            if not cur.fetchone():
                return {"success": False, "error": "Share link not found."}, 404
        return {"success": True}
    except Exception:
        conn.rollback()
        return {"success": False, "error": ctx["server_error"]("revoke_share")}, 500
    finally:
        conn.close()


@bp.route("/share-viewers/<int:share_id>")
@login_required
def share_viewers(share_id):
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("SELECT id FROM share_links WHERE id = %s AND owner_id = %s", (share_id, current_user.id))
        if not cur.fetchone():
            return {"error": "Share link not found."}, 404
        new = upgraded(cur)
        cur.execute(f"""SELECT u.username, sa.first_opened, {'sa.last_opened, sa.views' if new else 'NULL AS last_opened, 1 AS views'}
                        FROM share_access sa JOIN users u ON u.id = sa.viewer_id WHERE sa.share_link_id = %s
                        ORDER BY sa.first_opened DESC LIMIT 100""", (share_id,))
        viewers = [{"username": r["username"], "first_opened": iso(r["first_opened"]),
                    "last_opened": iso(r["last_opened"] or r["first_opened"]), "views": r["views"]} for r in cur.fetchall()]
        guests = {"count": 0, "views": 0, "first_opened": None, "last_opened": None}
        if new:
            cur.execute("""SELECT COUNT(*) AS n, COALESCE(SUM(views), 0) AS views, MIN(first_opened) AS first, MAX(last_opened) AS last
                           FROM share_guests WHERE share_link_id = %s""", (share_id,))
            g = cur.fetchone()
            guests = {"count": g["n"], "views": int(g["views"]), "first_opened": iso(g["first"]), "last_opened": iso(g["last"])}
        return {"viewers": viewers, "guests": guests}
    except Exception:
        return {"error": ctx["server_error"]("share_viewers")}, 500
    finally:
        conn.close()


# ---------------------------------------------------------------- the viewer's side
def inactive(code=404):
    return {"inactive": True, "error": INACTIVE}, code


def record_view(cur, link, owner_id, count_view):
    """Count this opening. Returns False when the link is full and this is a NEW viewer (nothing is recorded)."""
    now = utcnow()
    logged_in = current_user.is_authenticated
    if logged_in and current_user.id == owner_id:
        return True                                          # the owner looking at their own link isn't a viewer
    who_table, who_col, who_val = ("share_access", "viewer_id", current_user.id) if logged_in else \
                                  ("share_guests", "guest_hash", guest_hash(link["id"]))
    cur.execute(f"SELECT id FROM {who_table} WHERE share_link_id = %s AND {who_col} = %s", (link["id"], who_val))
    seen = cur.fetchone()
    if not seen:
        if link.get("max_viewers") is not None:
            cur.execute("""SELECT (SELECT COUNT(*) FROM share_access WHERE share_link_id = %s)
                                + (SELECT COUNT(*) FROM share_guests WHERE share_link_id = %s) AS n""", (link["id"], link["id"]))
            if cur.fetchone()["n"] >= link["max_viewers"]:
                return False
        if logged_in:
            cur.execute("INSERT INTO share_access (share_link_id, viewer_id, first_opened, last_opened, views) "
                        "VALUES (%s, %s, %s, %s, 1)", (link["id"], who_val, now, now))
        else:
            cur.execute("INSERT INTO share_guests (share_link_id, guest_hash, first_opened, last_opened, views) "
                        "VALUES (%s, %s, %s, %s, 1)", (link["id"], who_val, now, now))
    elif count_view:
        cur.execute(f"UPDATE {who_table} SET last_opened = %s, views = views + 1 WHERE id = %s", (now, seen["id"]))
    else:
        cur.execute(f"UPDATE {who_table} SET last_opened = %s WHERE id = %s", (now, seen["id"]))
    return True


@bp.route("/shared/<token>")
@limited("120 per minute")
def view_shared(token):
    if not 20 <= len(token) <= 64:
        return inactive()
    poll = request.args.get("poll") == "1"
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        new = upgraded(cur)
        cur.execute("SELECT * FROM share_links WHERE token = %s", (token,))
        link = cur.fetchone()
        if not link or link_state(link, utcnow()) != "active":
            return inactive()                                # revoked, expired and unknown look the same
        if not new and not current_user.is_authenticated:
            return {"error": "Log in to see this shared collection."}, 401      # before migration 009: as it always was
        owner_id = link["owner_id"]
        if new:
            if not record_view(cur, link, owner_id, count_view=not poll):
                conn.rollback()
                return inactive(403)
            conn.commit()
        elif current_user.id != owner_id:
            cur.execute("INSERT IGNORE INTO share_access (share_link_id, viewer_id) VALUES (%s, %s)", (link["id"], current_user.id))
            conn.commit()

        cur.execute("SELECT username FROM users WHERE id = %s", (owner_id,))
        owner = cur.fetchone()
        show_paid = bool(link.get("show_paid", 0))
        out = {"owner_name": owner["username"] if owner else "Unknown", "expires_at": iso(link["expires_at"]),
               "generated_at": utcnow().isoformat() + "Z", "show_paid": show_paid,
               "include_collection": bool(link.get("include_collection", 1)),
               "include_watchlist": bool(link.get("include_watchlist", 0)), "collection": [], "watchlist": [], "trades": []}

        if out["include_collection"]:
            cols, joins, honest = ctx["value_sql"](cur, "p.id", "c.card_condition")
            nullable = ctx["paid_nullable"](cur)          # asked BEFORE the big query: it runs its own query on this cursor, which fails ("Unread result found") while the collection rows are still waiting
            cur.execute(f"""SELECT c.quantity, c.price_paid, c.card_condition, p.name, p.set_name, p.image_url, p.poketrace_id, {cols}
                            FROM collection c JOIN products p ON c.product_id = p.id {joins}
                            WHERE c.user_id = %s ORDER BY c.date_added DESC LIMIT 2000""", (owner_id,))
            for item in cur.fetchall():
                paid = ctx["known_paid"](item.get("price_paid"), nullable)
                ctx["value_item"](item, honest)
                item["price_paid"] = paid if show_paid else None
                if not show_paid:
                    item.pop("price_paid", None)              # not even a null: the field simply isn't there
                out["collection"].append(item)

        if out["include_watchlist"]:
            cur.execute("""SELECT p.name, p.set_name, p.image_url, p.poketrace_id,
                           (SELECT price FROM price_history WHERE product_id = p.id ORDER BY recorded_at DESC LIMIT 1) AS latest_price
                           FROM products p WHERE p.user_id = %s AND p.on_watchlist = 1 ORDER BY p.created_at DESC LIMIT 2000""",
                        (owner_id,))
            out["watchlist"] = [dict(r, latest_price=float(r["latest_price"]) if r["latest_price"] is not None else None)
                                for r in cur.fetchall()]

        if link.get("include_trades", 1):
            cur.execute("SELECT * FROM trades WHERE user_id = %s ORDER BY trade_date DESC, id DESC", (owner_id,))
            for t in cur.fetchall():
                cur.execute("SELECT side, card_name, agreed_value FROM trade_items WHERE trade_id = %s", (t["id"],))
                items = cur.fetchall()
                side = lambda s: [{"name": i["card_name"], "agreed": float(i["agreed_value"]) if i["agreed_value"] is not None else None}   # noqa: E731
                                  for i in items if i["side"] == s]
                out["trades"].append({"id": t["id"], "trade_date": t["trade_date"].isoformat() if hasattr(t["trade_date"], "isoformat") else t["trade_date"],
                                      "accepted_at": iso(t.get("accepted_at")),
                                      "gave_cards": side("gave"), "got_cards": side("got"), "cash_amount": float(t["cash_amount"] or 0),
                                      "cash_direction": t["cash_direction"] or "none", "notes": t["notes"]})
        return out
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("view_shared")}, 500
    finally:
        conn.close()
