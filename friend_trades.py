"""Trade offers between friends (migration 014). A Flask Blueprint; app.py switches it on with one line:

    import friend_trades
    friend_trades.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error, paid_nullable=paid_nullable)

Nothing moves when an offer is sent. The friend sees it on the Trades page and can accept or decline; the sender can cancel.
Only when the friend ACCEPTS do cards move, in ONE database transaction (see accept_offer).

Routes (all JSON, all need a login; a stranger gets the same 404 as a missing offer):
  GET  /trade-offers                  offers I sent and offers I got (open ones first), with my copies to pick from for a friend's private cards
  GET  /trade-offers/count            {"incoming_open": n}: the number on the Trades tab
  POST /trade-offers                  {to_user, give:[{collection_id, quantity, agreed_value}], want:[{collection_id | poketrace_id+name, quantity, agreed_value}],
                                       cash_amount, cash_direction (paid | received | none: from MY side), notes}
  POST /trade-offers/<id>/accept      {picks: {item_id: collection_id}}   only the person it was sent to
  POST /trade-offers/<id>/decline     only the person it was sent to
  POST /trade-offers/<id>/cancel      only the sender

Never stored or shown: anyone's price paid. Without the tables (migration 014 not run) every route says "not available yet", GET /trade-offers
answers {"available": false}, and nothing else in the app changes.
"""
import math
import json_input
from datetime import datetime, timedelta, timezone

import mysql.connector
from flask import Blueprint, request
from flask_login import current_user, login_required

import friends
from timeutil import utc_iso, accepted_day, has_column

bp = Blueprint("friend_trades", __name__)
ctx = {}
LIMITS = {}
MAX_ITEMS = 20            # cards per side
MAX_OPEN_SENT = 20        # open offers one person can have out at once
MAX_QTY = 99
NOT_FOUND = ({"error": "Offer not found."}, 404)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def limited(rule):
    def wrap(fn):
        LIMITS[fn.__name__] = rule
        return fn
    return wrap


def init_app(app, *, db_config, limiter, server_error, paid_nullable):
    ctx.update(db_config=db_config, limiter=limiter, server_error=server_error, paid_nullable=paid_nullable)
    app.register_blueprint(bp)
    for name, rule in LIMITS.items():
        key = f"friend_trades.{name}"
        app.view_functions[key] = limiter.limit(rule)(app.view_functions[key])


def connect():
    return mysql.connector.connect(**ctx["db_config"])


def tables_ready(cursor):
    cursor.execute("""SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE()
                      AND table_name IN ('trade_offers', 'trade_offer_items', 'friendships', 'friend_sharing')""")
    return cursor.fetchone()["n"] == 4


def signs_on(cur):
    """True once the LP+/LP- database change (017) is made: offers and collection rows then carry the sign."""
    return has_column(cur, "trade_offer_items", "condition_sign") and has_column(cur, "collection", "condition_sign")


def not_ready():
    return {"error": "Trading with friends isn't available yet."}, 503


def close_offers_between(cursor, a, b):
    """Called when two people stop being friends: their open offers are closed (nothing moves). Safe before migration 014 (does nothing)."""
    cursor.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'trade_offers'")
    if not cursor.fetchone()["n"]:
        return 0
    cursor.execute("""UPDATE trade_offers SET status = 'closed', resolved_at = %s WHERE status = 'open'
                      AND ((from_user = %s AND to_user = %s) OR (from_user = %s AND to_user = %s))""", (utcnow(), a, b, b, a))
    return cursor.rowcount


def catalog_card(cursor, poketrace_id):
    """Name, set and picture of a card from OUR OWN data, never from the person who sends the offer: the card catalogue (market_cards) first, then a products
    row that the server made from PokeTrace. None when we do not know the card."""
    cursor.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'market_cards'")
    if cursor.fetchone()["n"]:
        cursor.execute("SELECT name, set_name, image_url FROM market_cards WHERE poketrace_id = %s AND name IS NOT NULL", (poketrace_id,))
        row = cursor.fetchone()
        if row:
            return row
    cursor.execute("SELECT name, set_name, image_url FROM products WHERE poketrace_id = %s ORDER BY id LIMIT 1", (poketrace_id,))
    return cursor.fetchone()


def money_or_none(raw):
    if raw in (None, ""):
        return None
    if isinstance(raw, bool):
        raise ValueError("value")
    val = float(raw)
    if not math.isfinite(val) or val < 0 or val > 1_000_000:
        raise ValueError("value")
    return round(val, 2)


def qty_of(raw):
    if isinstance(raw, bool):
        raise ValueError("quantity")
    q = int(raw if raw not in (None, "") else 1)
    if q < 1 or q > MAX_QTY:
        raise ValueError("quantity")
    return q


def text(raw, limit):
    return (raw if isinstance(raw, str) else "").strip()[:limit]


# ---------------------------------------------------------------- reading
def item_json(it):
    return {"id": it["id"], "name": it["card_name"], "set_name": it["set_name"], "image_url": it["image_url"], "poketrace_id": it["poketrace_id"],
            "card_condition": it["card_condition"], "condition_sign": it.get("condition_sign"), "quantity": it["quantity"], "agreed_value": float(it["agreed_value"]) if it["agreed_value"] is not None else None,
            "exact_copy": it["collection_id"] is not None}


@bp.route("/trade-offers/count", methods=["GET"])
@login_required
def offer_count():
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"incoming_open": 0, "available": False}
        cur.execute("SELECT COUNT(*) AS n FROM trade_offers WHERE to_user = %s AND status = 'open'", (current_user.id,))
        return {"incoming_open": cur.fetchone()["n"], "available": True}
    except Exception:
        return {"error": ctx["server_error"]("offer_count")}, 500
    finally:
        conn.close()


@bp.route("/trade-offers", methods=["GET"])
@login_required
def list_offers():
    me = current_user.id
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"available": False, "offers": [], "incoming_open": 0}
        cur.execute("""SELECT o.*, uf.username AS from_name, ut.username AS to_name FROM trade_offers o
                       JOIN users uf ON uf.id = o.from_user JOIN users ut ON ut.id = o.to_user
                       WHERE (o.from_user = %s OR o.to_user = %s)
                         AND (o.status = 'open' OR o.resolved_at >= %s)
                       ORDER BY (o.status = 'open') DESC, o.id DESC LIMIT 60""", (me, me, utcnow().replace(microsecond=0) - timedelta(days=30)))
        offers = cur.fetchall()
        out = []
        for o in offers:
            mine_is_sender = o["from_user"] == me
            cur.execute("SELECT * FROM trade_offer_items WHERE offer_id = %s ORDER BY id", (o["id"],))
            items = cur.fetchall()
            give_side, get_side = ("from", "to") if mine_is_sender else ("to", "from")
            i_give = [item_json(i) for i in items if i["side"] == give_side]
            i_get = [item_json(i) for i in items if i["side"] == get_side]
            if not mine_is_sender and o["status"] == "open":
                # a friend's private card was named without a copy: show MY copies so I can pick which one goes
                for src, j in zip([i for i in items if i["side"] == give_side], i_give):
                    if src["collection_id"] is None:
                        cur.execute(f"""SELECT c.id AS collection_id, c.card_condition{", c.condition_sign" if signs_on(cur) else ""}, c.quantity, c.date_added, p.name, p.set_name, p.image_url FROM collection c
                                       JOIN products p ON p.id = c.product_id WHERE c.user_id = %s AND p.poketrace_id = %s ORDER BY c.date_added""", (me, src["poketrace_id"]))
                        mine = cur.fetchall()
                        j["my_copies"] = [{"collection_id": r["collection_id"], "card_condition": r["card_condition"], "condition_sign": r.get("condition_sign"), "quantity": r["quantity"] or 1,
                                           "date_added": utc_iso(r["date_added"])} for r in mine]
                        if mine:                                       # the person who gives the card sees the name, set and picture of THEIR OWN copy
                            j["name"], j["set_name"], j["image_url"] = mine[0]["name"], mine[0]["set_name"], mine[0]["image_url"]
            cash, direction = float(o["cash_amount"] or 0), o["cash_direction"]
            if not mine_is_sender:                                     # stored from the sender's side: flip it for the friend
                direction = {"paid": "received", "received": "paid"}.get(direction, direction)
            out.append({"id": o["id"], "direction": "outgoing" if mine_is_sender else "incoming", "status": o["status"],
                        "other": {"id": o["to_user"] if mine_is_sender else o["from_user"], "username": o["to_name"] if mine_is_sender else o["from_name"]},
                        "created_at": utc_iso(o["created_at"]), "resolved_at": utc_iso(o["resolved_at"]),
                        "cash_amount": cash, "cash_direction": direction, "notes": o["notes"], "i_give": i_give, "i_get": i_get})
        return {"available": True, "offers": out, "incoming_open": sum(1 for o in out if o["direction"] == "incoming" and o["status"] == "open")}
    except Exception:
        return {"error": ctx["server_error"]("list_offers")}, 500
    finally:
        conn.close()


# ---------------------------------------------------------------- sending
@bp.route("/trade-offers", methods=["POST"])
@login_required
@limited("20 per hour")
def send_offer():
    me = current_user.id
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return {"error": "Send the offer as JSON."}, 400
    try:
        to_user = int(data.get("to_user"))
        give, want = data.get("give") or [], data.get("want") or []
        if not isinstance(give, list) or not isinstance(want, list) or len(give) > MAX_ITEMS or len(want) > MAX_ITEMS:
            raise ValueError("lists")
        cash = money_or_none(data.get("cash_amount")) or 0
        direction = data.get("cash_direction") or "none"
        if direction not in ("none", "paid", "received"):
            raise ValueError("cash")
        if direction == "none":
            cash = 0
    except (TypeError, ValueError):
        return {"error": "Check the offer: cards (up to 20 a side), a friend, and cash as a number of 0 or more."}, 400
    if not give and not want:
        return {"error": "Add at least one card, on either side."}, 400
    if to_user == me:
        return {"error": "Pick a friend."}, 400
    notes = text(data.get("notes"), 500) or None

    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        sign_on = signs_on(cur)
        if not friends.are_friends(cur, me, to_user):
            return {"error": "You can only send offers to your friends."}, 403           # same answer for a stranger and a missing id
        cur.execute("SELECT COUNT(*) AS n FROM trade_offers WHERE from_user = %s AND status = 'open'", (me,))
        if cur.fetchone()["n"] >= MAX_OPEN_SENT:
            return {"error": "You have 20 open offers already. Cancel some before sending more."}, 429
        cur.execute("SELECT share_collection FROM friend_sharing WHERE user_id = %s", (to_user,))
        row = cur.fetchone()
        friend_shares = bool(row and row["share_collection"])

        items = []                                                     # (side, collection_id, product_id, poketrace_id, name, set, image, condition, qty, value)
        used = {}
        for side, owner, entries in (("from", me, give), ("to", to_user, want)):
            for e in entries:
                if not isinstance(e, dict):
                    return {"error": "Check the cards in the offer."}, 400
                qty, value = qty_of(e.get("quantity")), money_or_none(e.get("agreed_value"))
                cid = e.get("collection_id")
                if cid not in (None, ""):
                    cid = int(cid)
                    if side == "to" and not friend_shares:
                        return {"error": "That friend does not share their collection, so their cards cannot be picked from it."}, 403
                    cur.execute(f"""SELECT c.id, c.product_id, c.quantity, c.card_condition{", c.condition_sign" if sign_on else ""}, p.name, p.set_name, p.image_url, p.poketrace_id FROM collection c
                                   JOIN products p ON p.id = c.product_id WHERE c.id = %s AND c.user_id = %s""", (cid, owner))
                    c = cur.fetchone()
                    if not c:
                        return {"error": "One of those copies is not in the collection any more. Reload and pick again."}, 409
                    used[(side, cid)] = used.get((side, cid), 0) + qty
                    if used[(side, cid)] > (c["quantity"] or 1):
                        return {"error": f"Only {c['quantity'] or 1} of {c['name']} in that copy."}, 409
                    items.append((side, cid, c["product_id"], c["poketrace_id"], c["name"], c["set_name"], c["image_url"], c["card_condition"], qty, value, c.get("condition_sign")))
                elif side == "to":
                    pid = text(e.get("poketrace_id"), 64)
                    if not pid:
                        return {"error": "Pick the card your friend gives."}, 400
                    known = catalog_card(cur, pid)                      # the name, set and picture come from OUR data; what the sender typed is ignored
                    if not known:
                        return {"error": "We do not know that card. Search for it and pick it from the list."}, 400
                    items.append((side, None, None, pid, known["name"], known["set_name"], known["image_url"], None, qty, value, None))
                else:
                    return {"error": "Pick the exact copy from your collection for each card you give."}, 400

        cur.execute("""INSERT INTO trade_offers (from_user, to_user, status, cash_amount, cash_direction, notes, created_at) VALUES (%s, %s, 'open', %s, %s, %s, %s)""",
                    (me, to_user, cash, direction, notes, utcnow()))
        offer_id = cur.lastrowid
        if sign_on:
            cur.executemany("""INSERT INTO trade_offer_items (offer_id, side, collection_id, product_id, poketrace_id, card_name, set_name, image_url, card_condition, quantity, agreed_value, condition_sign)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                            [(offer_id, i[0], i[1], i[2], i[3], i[4], i[5], i[6], i[7], i[8], i[9], i[10]) for i in items])
        else:
            cur.executemany("""INSERT INTO trade_offer_items (offer_id, side, collection_id, product_id, poketrace_id, card_name, set_name, image_url, card_condition, quantity, agreed_value)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                            [(offer_id, i[0], i[1], i[2], i[3], i[4], i[5], i[6], i[7], i[8], i[9]) for i in items])
        conn.commit()
        return {"success": True, "offer_id": offer_id}
    except (TypeError, ValueError):
        conn.rollback()
        return {"error": "Check the offer: quantities and values must be numbers."}, 400
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("send_offer")}, 500
    finally:
        conn.close()


# ---------------------------------------------------------------- answering
def end_offer(offer_id, who, new_status, from_sender):
    """Decline (receiver) or cancel (sender) an open offer. Nothing moves."""
    me = current_user.id
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        conn.commit()                                                 # (ends the read above, so the real transaction starts clean)
        conn.start_transaction()
        cur.execute("SELECT * FROM trade_offers WHERE id = %s FOR UPDATE", (offer_id,))
        o = cur.fetchone()
        if not o or (o["from_user"] if from_sender else o["to_user"]) != me:
            conn.rollback()
            return NOT_FOUND
        if o["status"] != "open":
            conn.rollback()
            return {"error": f"This offer is not open any more (it was {o['status']})."}, 409
        cur.execute("UPDATE trade_offers SET status = %s, resolved_at = %s WHERE id = %s", (new_status, utcnow(), offer_id))
        conn.commit()
        return {"success": True}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"](who)}, 500
    finally:
        conn.close()


@bp.route("/trade-offers/<int:offer_id>/decline", methods=["POST"])
@login_required
@limited("60 per hour")
def decline_offer(offer_id):
    return end_offer(offer_id, "decline_offer", "declined", from_sender=False)


@bp.route("/trade-offers/<int:offer_id>/cancel", methods=["POST"])
@login_required
@limited("60 per hour")
def cancel_offer(offer_id):
    return end_offer(offer_id, "cancel_offer", "cancelled", from_sender=True)


def ensure_product(cur, user_id, src_product_id):
    """The user's OWN products row for the same card (never on their watchlist unless they already had it there), made from the giver's row if missing."""
    cur.execute("SELECT * FROM products WHERE id = %s", (src_product_id,))
    src = cur.fetchone()
    if src["poketrace_id"]:
        cur.execute("SELECT id FROM products WHERE user_id = %s AND poketrace_id = %s LIMIT 1", (user_id, src["poketrace_id"]))
    else:
        cur.execute("SELECT id FROM products WHERE user_id = %s AND name = %s AND set_name <=> %s AND card_number <=> %s LIMIT 1",
                    (user_id, src["name"], src["set_name"], src["card_number"]))
    row = cur.fetchone()
    if row:
        return row["id"]
    cur.execute("""INSERT INTO products (user_id, on_watchlist, name, type, set_name, card_number, poketrace_id, poketrace_history, poketrace_stats, image_url)
                   VALUES (%s, 0, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (user_id, src["name"], src["type"], src["set_name"], src["card_number"], src["poketrace_id"], src["poketrace_history"], src["poketrace_stats"], src["image_url"]))
    new_id = cur.lastrowid
    cur.execute("SELECT price FROM price_history WHERE product_id = %s ORDER BY recorded_at DESC LIMIT 1", (src_product_id,))
    p = cur.fetchone()
    if p:
        cur.execute("INSERT INTO price_history (product_id, price) VALUES (%s, %s)", (new_id, p["price"]))
    return new_id


def write_trade(cur, user_id, day, cash, direction, notes, gave, got, moment=None):
    """The accepted trade, in this person's own Trades list. gave/got: [(product_id, name, agreed_value)].
    day = the calendar day written as trade_date. moment = the UTC moment of the accept: when the trades table has the accepted_at column (database change 015) it is
    stored too, and the page shows each visitor's own day from it. Without the column only the day is written (works exactly as before)."""
    if moment is not None and has_column(cur, "trades", "accepted_at"):
        cur.execute("INSERT INTO trades (user_id, trade_date, cash_amount, cash_direction, notes, accepted_at) VALUES (%s, %s, %s, %s, %s, %s)", (user_id, day, cash, direction, notes, moment))
    else:
        cur.execute("INSERT INTO trades (user_id, trade_date, cash_amount, cash_direction, notes) VALUES (%s, %s, %s, %s, %s)", (user_id, day, cash, direction, notes))
    tid = cur.lastrowid
    for side, lst in (("gave", gave), ("got", got)):
        for pid, name, val in lst:
            cur.execute("INSERT INTO trade_items (trade_id, side, product_id, card_name, agreed_value) VALUES (%s, %s, %s, %s, %s)", (tid, side, pid, name, val))
    return tid


@bp.route("/trade-offers/<int:offer_id>/accept", methods=["POST"])
@login_required
@limited("60 per hour")
def accept_offer(offer_id):
    """The friend says yes. ONE transaction: lock the offer, check the friendship, lock every copy involved (always in id order), check each is still there
    in the quantity offered, and only then move the cards both ways and write the trade into both histories. Anything wrong: nothing moves and the answer
    names the card. Two accepts at once (or two tabs) queue on the offer's row lock; the second sees "accepted" and does nothing."""
    me = current_user.id
    body = json_input.body()
    picks = body.get("picks") if isinstance(body.get("picks"), dict) else {}
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return not_ready()
        conn.commit()                                                 # (ends the read above, so the real transaction starts clean)
        conn.start_transaction()
        cur.execute("SELECT * FROM trade_offers WHERE id = %s FOR UPDATE", (offer_id,))
        o = cur.fetchone()
        if not o or o["to_user"] != me:
            conn.rollback()
            return NOT_FOUND
        if o["status"] != "open":
            conn.rollback()
            return {"error": f"This offer is not open any more (it was {o['status']}). Nothing moved."}, 409
        a, b = o["from_user"], o["to_user"]
        if not friends.are_friends(cur, a, b):
            cur.execute("UPDATE trade_offers SET status = 'closed', resolved_at = %s WHERE id = %s", (utcnow(), offer_id))
            conn.commit()
            return {"error": "You are not friends any more, so this offer was closed. Nothing moved."}, 409
        cur.execute("SELECT * FROM trade_offer_items WHERE offer_id = %s ORDER BY id", (offer_id,))
        items = cur.fetchall()
        giver_of = lambda it: a if it["side"] == "from" else b      # noqa: E731

        # 1. which exact copy for each card (a friend's private card has none yet: the one copy I own, or the one I picked)
        need_pick, gone, chosen = [], [], {}
        for it in items:
            cid = it["collection_id"]
            if cid is None:
                pick = picks.get(str(it["id"]))
                cur.execute("""SELECT c.id FROM collection c JOIN products p ON p.id = c.product_id WHERE c.user_id = %s AND p.poketrace_id = %s ORDER BY c.id""",
                            (giver_of(it), it["poketrace_id"]))
                own = [r["id"] for r in cur.fetchall()]
                if pick not in (None, ""):
                    try:
                        pick = int(pick)
                    except (TypeError, ValueError):
                        pick = None
                    cid = pick if pick in own else None
                elif len(own) == 1:
                    cid = own[0]
                elif len(own) > 1:
                    need_pick.append(it["card_name"])
                    continue
            if cid is None:
                gone.append(it["card_name"])
            else:
                chosen[it["id"]] = cid
        if need_pick or gone:
            conn.rollback()
            if gone:
                return {"error": "Card gone: " + ", ".join(sorted(set(gone))) + ". Nothing moved.", "problems": gone}, 409
            return {"error": "Pick which copy you give for: " + ", ".join(need_pick) + ". Nothing moved.", "need_pick": need_pick}, 409

        # 2. lock the copies (in id order, so two accepts never wait on each other in a circle) and check each one
        cids = sorted(set(chosen.values()))
        sign_on = signs_on(cur)
        cur.execute(f"SELECT id, user_id, product_id, quantity, card_condition{', condition_sign' if sign_on else ''} FROM collection WHERE id IN ({','.join(['%s'] * len(cids))}) ORDER BY id FOR UPDATE", cids)
        rows = {r["id"]: r for r in cur.fetchall()}
        wanted, changed = {}, []
        for it in items:
            wanted[chosen[it["id"]]] = wanted.get(chosen[it["id"]], 0) + it["quantity"]
        for it in items:
            cid = chosen[it["id"]]
            r = rows.get(cid)
            ok = r is not None and r["user_id"] == giver_of(it) and (it["product_id"] is None or r["product_id"] == it["product_id"]) and (r["quantity"] or 1) >= wanted[cid]
            if ok and it["collection_id"] is None:
                cur.execute("SELECT poketrace_id FROM products WHERE id = %s", (r["product_id"],))
                ok = cur.fetchone()["poketrace_id"] == it["poketrace_id"]
            if not ok:
                gone.append(it["card_name"])
            elif it["collection_id"] is not None and ((r["card_condition"] or "NEAR_MINT") != (it["card_condition"] or "NEAR_MINT")
                                                      or (r.get("condition_sign") or None) != (it.get("condition_sign") or None)):
                changed.append(it["card_name"])                        # the copy is not in the condition the offer showed
        if gone:
            conn.rollback()
            return {"error": "Card gone: " + ", ".join(sorted(set(gone))) + ". Nothing moved.", "problems": sorted(set(gone))}, 409

        if changed:
            conn.rollback()
            names = ", ".join(sorted(set(changed)))
            return {"error": f"Card changed since the offer was sent: {names}. Nothing moved. Ask for a new offer.", "changed": sorted(set(changed))}, 409

        # 3. move the cards
        nullable = ctx["paid_nullable"](cur)
        gave = {a: [], b: []}
        got = {a: [], b: []}
        for it in items:
            giver = giver_of(it)
            taker = b if giver == a else a
            r = rows[chosen[it["id"]]]
            giver_pid = r["product_id"]
            if (r["quantity"] or 1) > it["quantity"]:
                cur.execute("UPDATE collection SET quantity = %s WHERE id = %s", ((r["quantity"] or 1) - it["quantity"], r["id"]))
                r["quantity"] = (r["quantity"] or 1) - it["quantity"]
            else:
                cur.execute("DELETE FROM collection WHERE id = %s", (r["id"],))
                r["quantity"] = 0
            taker_pid = ensure_product(cur, taker, giver_pid)
            paid = it["agreed_value"]                                  # the agreed value, or unknown: NEVER the giver's own price paid
            if paid is None and not nullable:
                paid = 0
            if sign_on:
                cur.execute("""INSERT INTO collection (user_id, product_id, quantity, price_paid, priority, card_condition, condition_sign) VALUES (%s, %s, %s, %s, 'normal', %s, %s)""",
                            (taker, taker_pid, it["quantity"], paid, r["card_condition"] or "NEAR_MINT", r.get("condition_sign")))
            else:
                cur.execute("""INSERT INTO collection (user_id, product_id, quantity, price_paid, priority, card_condition) VALUES (%s, %s, %s, %s, 'normal', %s)""",
                            (taker, taker_pid, it["quantity"], paid, r["card_condition"] or "NEAR_MINT"))
            gave[giver].append((giver_pid, it["card_name"], it["agreed_value"]))
            got[taker].append((taker_pid, it["card_name"], it["agreed_value"]))

        # 4. each person's own trade record
        now = utcnow().replace(microsecond=0)
        day = accepted_day(body.get("local_day"), now)                 # the accepting person's own day when it is believable, else the UTC day
        cash = float(o["cash_amount"] or 0)
        d = o["cash_direction"]
        flipped = {"paid": "received", "received": "paid"}.get(d, d)
        write_trade(cur, a, day, cash, d, o["notes"], gave[a], got[a], now)
        write_trade(cur, b, day, cash, flipped, o["notes"], gave[b], got[b], now)
        cur.execute("UPDATE trade_offers SET status = 'accepted', resolved_at = %s WHERE id = %s", (utcnow(), offer_id))
        conn.commit()
        return {"success": True}
    except mysql.connector.Error as e:
        conn.rollback()
        if e.errno in (1205, 1213):                                    # lock wait timeout / deadlock: nothing was changed
            return {"error": "That was busy. Nothing moved; please try again."}, 409
        return {"error": ctx["server_error"]("accept_offer")}, 500
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("accept_offer")}, 500
    finally:
        conn.close()
