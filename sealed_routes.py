"""Sealed products (booster boxes, ETBs, bundles...): search, product page data, and what people own (migration 013).
A Flask Blueprint, so app.py only needs one line to switch it on:

    import sealed_routes
    sealed_routes.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error, parse_paid=parse_paid)

Routes (JSON):
  GET    /sealed/search?q=&set=&kind=&limit=&offset=   public: products by name words, set slug and kind (family)
  GET    /sealed/<id>                          public: one product with 1 year of daily prices and the 7/30-day change
  GET    /sealed/holdings                      mine: what I own, value, profit and loss (login)
  POST   /sealed/holdings                      {"sealed_id","quantity","price_paid"?}  add (login)
  POST   /sealed/holdings/<id>                 {"quantity"?,"price_paid"?}  change (login)
  DELETE /sealed/holdings/<id>                 remove (login)

Prices are never invented: a product with no price shows price null and counts as "no price" in the totals.
Profit and loss only compares holdings that have BOTH a price paid and a price now, same rule as cards.
Without the tables (migration not run) every route answers {"available": false} / 503 and nothing else changes.
"""
import mysql.connector
import json_input
from flask import Blueprint, request
from flask_login import current_user, login_required

bp = Blueprint("sealed", __name__)
ctx = {}
LIMITS = {}
MAX_QTY = 10000
MAX_PAGE = 48            # the most products one search answer holds; "offset" gets the next ones
LOW_DATA_SALES = 10


def limited(rule):
    def wrap(fn):
        LIMITS[fn.__name__] = rule
        return fn
    return wrap


def init_app(app, *, db_config, limiter, server_error, parse_paid):
    ctx.update(db_config=db_config, limiter=limiter, server_error=server_error, parse_paid=parse_paid)
    app.register_blueprint(bp)
    for name, rule in LIMITS.items():
        key = f"sealed.{name}"
        app.view_functions[key] = limiter.limit(rule)(app.view_functions[key])


def connect():
    return mysql.connector.connect(**ctx["db_config"])


def tables_ready(cursor):
    cursor.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() "
                   "AND table_name IN ('sealed_products', 'sealed_price_history', 'sealed_holdings')")
    return cursor.fetchone()["n"] == 3


def num(value):
    return None if value is None else float(value)


def product_json(r):
    sales = r.get("sale_count") or 0
    return {"id": r["id"], "name": r["name"], "set_slug": r["set_slug"], "set_name": r["set_name"], "kind": r["family"],
            "image_url": r["image_url"], "price": num(r["price"]), "avg7d": num(r["avg7d"]), "avg30d": num(r["avg30d"]),
            "sale_count": sales, "low_data": sales < LOW_DATA_SALES, "price_source": r["price_source"]}


def change_pct(now, before):
    if now is None or not before:
        return None
    return round((now - before) / before * 100, 1)


COLS = "id, name, set_slug, set_name, family, image_url, price, avg7d, avg30d, sale_count, price_source"


@bp.route("/sealed/search")
@limited("120 per minute;5000 per day")
def sealed_search():
    words = [w for w in (request.args.get("q") or "").lower().split() if w][:6]
    set_slug = (request.args.get("set") or "").strip()[:100]
    kind = (request.args.get("kind") or "").strip()[:40]
    try:
        limit = max(1, min(int(request.args.get("limit") or 40), MAX_PAGE))
        offset = max(0, min(int(request.args.get("offset") or 0), 100000))
    except ValueError:
        limit, offset = 40, 0
    where, args = [], []
    for w in words:
        where.append("(LOWER(name) LIKE %s OR LOWER(set_name) LIKE %s)")
        args += [f"%{w}%", f"%{w}%"]
    if set_slug:
        where.append("set_slug = %s")
        args.append(set_slug)
    if kind:
        where.append("family = %s")
        args.append(kind)
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"available": False, "results": []}
        cur.execute(f"SELECT {COLS} FROM sealed_products" + (" WHERE " + " AND ".join(where) if where else "")
                    + " ORDER BY (price IS NULL), sale_count DESC, name, id LIMIT %s OFFSET %s", args + [limit + 1, offset])
        rows = cur.fetchall()
        return {"available": True, "results": [product_json(r) for r in rows[:limit]], "has_more": len(rows) > limit}
    except Exception:
        return {"error": ctx["server_error"]("sealed_search")}, 500
    finally:
        conn.close()


@bp.route("/sealed/<int:sealed_id>")
@limited("120 per minute;5000 per day")
def sealed_one(sealed_id):
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"available": False}, 503
        cur.execute(f"SELECT {COLS} FROM sealed_products WHERE id = %s", (sealed_id,))
        row = cur.fetchone()
        if not row:
            return {"error": "Product not found."}, 404
        cur.execute("SELECT day, price FROM sealed_price_history WHERE sealed_id = %s AND day >= CURDATE() - INTERVAL 365 DAY ORDER BY day",
                    (sealed_id,))
        history = [{"day": h["day"].isoformat(), "price": float(h["price"])} for h in cur.fetchall()]
        out = product_json(row)
        out["change7d_pct"] = change_pct(out["price"], out["avg7d"])
        out["change30d_pct"] = change_pct(out["price"], out["avg30d"])
        return {"available": True, "product": out, "history": history}
    except Exception:
        return {"error": ctx["server_error"]("sealed_one")}, 500
    finally:
        conn.close()


def holding_json(r):
    qty = r["quantity"] or 1
    paid, price = num(r["price_paid"]), num(r["price"])
    return {"id": r["id"], "sealed_id": r["sealed_id"], "name": r["name"], "set_name": r["set_name"], "kind": r["family"],
            "image_url": r["image_url"], "quantity": qty, "price_paid": paid, "current_price": price,
            "total_paid": None if paid is None else round(paid * qty, 2),
            "total_value": None if price is None else round(price * qty, 2),
            "profit_loss": None if paid is None or price is None else round((price - paid) * qty, 2),
            "date_added": r["date_added"].isoformat() if r["date_added"] else None}


@bp.route("/sealed/holdings")
@login_required
def holdings_list():
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"available": False, "items": [], "stats": None}
        cur.execute("""SELECT h.id, h.sealed_id, h.quantity, h.price_paid, h.date_added, p.name, p.set_name, p.family,
                              p.image_url, p.price FROM sealed_holdings h JOIN sealed_products p ON p.id = h.sealed_id
                       WHERE h.user_id = %s ORDER BY h.date_added DESC""", (current_user.id,))
        items = [holding_json(r) for r in cur.fetchall()]
        both = [i for i in items if i["total_paid"] is not None and i["total_value"] is not None]
        stats = {"total_paid": round(sum(i["total_paid"] for i in items if i["total_paid"] is not None), 2),
                 "total_value": round(sum(i["total_value"] for i in items if i["total_value"] is not None), 2),
                 "unrealized_pnl": round(sum(i["total_value"] - i["total_paid"] for i in both), 2),
                 "unpriced_count": sum(1 for i in items if i["price_paid"] is None),
                 "no_price_count": sum(1 for i in items if i["current_price"] is None)}
        return {"available": True, "items": items, "stats": stats}
    except Exception:
        return {"error": ctx["server_error"]("holdings_list")}, 500
    finally:
        conn.close()


def read_quantity(raw):
    try:
        qty = int(raw)
    except (TypeError, ValueError):
        return None, "Quantity must be a whole number"
    if qty < 1 or qty > MAX_QTY:
        return None, f"Quantity must be between 1 and {MAX_QTY}"
    return qty, None


@bp.route("/sealed/holdings", methods=["POST"])
@login_required
@limited("120 per hour")
def holdings_add():
    data = json_input.body()
    qty, err = read_quantity(data.get("quantity", 1))
    if err:
        return {"error": err}, 400
    paid, err = ctx["parse_paid"](data.get("price_paid"))
    if err:
        return {"error": err}, 400
    try:
        sealed_id = int(data.get("sealed_id"))
    except (TypeError, ValueError):
        return {"error": "Choose a product."}, 400
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"error": "Sealed products aren't available yet."}, 503
        cur.execute("SELECT id FROM sealed_products WHERE id = %s", (sealed_id,))
        if not cur.fetchone():
            return {"error": "Product not found."}, 404
        cur.execute("INSERT INTO sealed_holdings (user_id, sealed_id, quantity, price_paid) VALUES (%s, %s, %s, %s)",
                    (current_user.id, sealed_id, qty, paid))
        conn.commit()
        return {"success": True, "id": cur.lastrowid}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("holdings_add")}, 500
    finally:
        conn.close()


@bp.route("/sealed/holdings/<int:holding_id>", methods=["POST"])
@login_required
@limited("240 per hour")
def holdings_update(holding_id):
    data = json_input.body()
    sets, args = [], []
    if "quantity" in data:
        qty, err = read_quantity(data["quantity"])
        if err:
            return {"error": err}, 400
        sets.append("quantity = %s")
        args.append(qty)
    if "price_paid" in data:
        paid, err = ctx["parse_paid"](data["price_paid"])
        if err:
            return {"error": err}, 400
        sets.append("price_paid = %s")
        args.append(paid)
    if not sets:
        return {"error": "Nothing to change."}, 400
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"error": "Sealed products aren't available yet."}, 503
        cur.execute("SELECT id FROM sealed_holdings WHERE id = %s AND user_id = %s", (holding_id, current_user.id))
        if not cur.fetchone():
            return {"error": "Not found."}, 404
        cur.execute(f"UPDATE sealed_holdings SET {', '.join(sets)} WHERE id = %s AND user_id = %s", args + [holding_id, current_user.id])
        conn.commit()
        return {"success": True}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("holdings_update")}, 500
    finally:
        conn.close()


@bp.route("/sealed/holdings/<int:holding_id>", methods=["DELETE"])
@login_required
def holdings_delete(holding_id):
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not tables_ready(cur):
            return {"error": "Sealed products aren't available yet."}, 503
        cur.execute("DELETE FROM sealed_holdings WHERE id = %s AND user_id = %s", (holding_id, current_user.id))
        conn.commit()
        if cur.rowcount == 0:
            return {"error": "Not found."}, 404
        return {"success": True}
    except Exception:
        conn.rollback()
        return {"error": ctx["server_error"]("holdings_delete")}, 500
    finally:
        conn.close()
