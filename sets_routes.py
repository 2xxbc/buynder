"""Browse by set: a list of every set, and every card in a set (read-only, no database writes).
A Flask Blueprint, so app.py only needs two lines to switch it on:

    import sets_routes
    sets_routes.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error)

Routes (JSON, public):
  GET /sets/list?q=                          every set: name, cards, printings, sealed products, release date
  GET /sets/<slug>/cards?q=&sort=&limit=&offset=   the set's cards, one page at a time, with the total

Why this does not reuse /market-sets: that route only lists cards that sell often (avg30d >= 10 and 50+ sales),
so Base Set showed 18 cards instead of its real ~100. These routes read market_cards directly, with no price
or sales filter, so commons and uncommons are included.

What "cards" means here: market_cards keeps one row per PRINTING (Normal, Reverse Holofoil, 1st Edition...).
"cards" = different card numbers, "printings" = rows. Every printing is listed, with its variant name.

Sorts: best (name match score; only meaningful with q), selling (30-day sale_count), price_high, price_low,
name, number. Cards without a price (NULL or 0) go last in both price sorts. Every sort ends with the row's
poketrace_id, so the order is total: paging never repeats or skips a card.
"""
import json
import os
import re
import time

import mysql.connector
from flask import Blueprint, request

bp = Blueprint("sets", __name__)
ctx = {}
LIMITS = {}
INFO_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "set_info.json")
SORTS = ("best", "selling", "price_high", "price_low", "name", "number")
PAGE = 48
MAX_PAGE = PAGE          # no larger pages than the site itself asks for
MAX_WORDS = 6

# A card with no usable price: NULL or 0.
HAS_PRICE = "(avg IS NOT NULL AND avg > 0)"
NUMBER_KEY = ("(card_number IS NULL OR card_number NOT REGEXP '^[0-9]'), "
              "CAST(SUBSTRING_INDEX(card_number, '/', 1) AS UNSIGNED), card_number, name")


def limited(rule):
    def wrap(fn):
        LIMITS[fn.__name__] = rule
        return fn
    return wrap


def init_app(app, *, db_config, limiter, server_error):
    ctx.update(db_config=db_config, limiter=limiter, server_error=server_error)
    app.register_blueprint(bp)
    for name, rule in LIMITS.items():
        key = f"sets.{name}"
        app.view_functions[key] = limiter.limit(rule)(app.view_functions[key])


def connect():
    return mysql.connector.connect(**ctx["db_config"])


_info = {"mtime": None, "data": {}}


def set_info():
    """set_info.json (built by scripts/build_set_info.py): {slug: {name, released}}. Missing file = no dates."""
    try:
        mtime = os.path.getmtime(INFO_FILE)
        if mtime != _info["mtime"]:
            with open(INFO_FILE, encoding="utf-8") as f:
                _info.update(mtime=mtime, data=json.load(f))
    except (OSError, ValueError):
        _info.update(mtime=None, data={})
    return _info["data"]


def released(slug):
    info = set_info()
    return (info.get(slug) or {}).get("released")


def sealed_slug_for(card_slug, sealed_slugs):
    """Sealed products sometimes use the plain slug where the cards use an 'ex-' one (Unseen Forces vs
    EX Unseen Forces). Returns the sealed set slug that belongs to this card set, or None."""
    if card_slug in sealed_slugs:
        return card_slug
    if card_slug.startswith("ex-") and card_slug[3:] in sealed_slugs:
        return card_slug[3:]
    return None


def num(value):
    return None if value is None else float(value)


def words_of(text):
    return [w for w in re.split(r"\s+", (text or "").lower().strip()) if w][:MAX_WORDS]


def like(word):
    return "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def set_rows(cur):
    """One dict per set: cards come from market_cards, sealed counts from sealed_products (when its table exists)."""
    cur.execute("SELECT set_slug AS slug, MAX(set_name) AS name, COUNT(*) AS printings, "
                "COUNT(DISTINCT card_number) AS cards FROM market_cards WHERE set_slug IS NOT NULL GROUP BY set_slug")
    sets = {r["slug"]: {"slug": r["slug"], "name": r["name"], "cards": r["cards"], "printings": r["printings"], "sealed": 0}
            for r in cur.fetchall()}
    sealed = {}
    try:
        cur.execute("SELECT set_slug AS slug, MAX(set_name) AS name, COUNT(*) AS n FROM sealed_products "
                    "WHERE set_slug IS NOT NULL GROUP BY set_slug")
        sealed = {r["slug"]: r for r in cur.fetchall()}
    except mysql.connector.Error:
        sealed = {}
    claimed = set()
    for slug, row in sets.items():
        mine = sealed_slug_for(slug, sealed)
        if mine:
            row["sealed"] = sealed[mine]["n"]
            row["sealed_slug"] = mine
            claimed.add(mine)
    for slug, r in sealed.items():     # sets that have sealed products but no cards at all
        if slug not in claimed and slug not in sets:
            sets[slug] = {"slug": slug, "name": r["name"], "cards": 0, "printings": 0, "sealed": r["n"], "sealed_slug": slug}
    for row in sets.values():
        row["released"] = released(row["slug"])
    return sets


def one_set(cur, slug):
    """Same facts as one entry of set_rows(), for a single slug, without scanning the whole table.
    Accepts the card slug (ex-unseen-forces) or the sealed one (unseen-forces). None = no such set."""
    def cards_of(card_slug):
        cur.execute("SELECT MAX(set_name) AS name, COUNT(*) AS printings, COUNT(DISTINCT card_number) AS cards "
                    "FROM market_cards WHERE set_slug = %s", (card_slug,))
        r = cur.fetchone()
        return r if r and r["printings"] else None

    def sealed_of(sealed_slug):
        try:
            cur.execute("SELECT MAX(set_name) AS name, COUNT(*) AS n FROM sealed_products WHERE set_slug = %s", (sealed_slug,))
            r = cur.fetchone()
        except mysql.connector.Error:
            return None
        return r if r and r["n"] else None

    for card_slug in (slug, "ex-" + slug):
        c = cards_of(card_slug)
        if c:
            s = sealed_of(card_slug) or (sealed_of(card_slug[3:]) if card_slug.startswith("ex-") else None)
            sealed_slug = card_slug if sealed_of(card_slug) else (card_slug[3:] if s else None)
            return {"slug": card_slug, "name": c["name"], "cards": c["cards"], "printings": c["printings"],
                    "sealed": s["n"] if s else 0, "sealed_slug": sealed_slug, "released": released(card_slug)}
    s = sealed_of(slug)
    if s:
        return {"slug": slug, "name": s["name"], "cards": 0, "printings": 0, "sealed": s["n"], "sealed_slug": slug,
                "released": released(slug)}
    return None


_cache = {"at": 0.0, "rows": []}
CACHE_SECONDS = 60


def cached_set_rows(cur):
    """The all-sets table takes ~0.4 s to build and changes once a night, so keep it for a minute."""
    if time.time() - _cache["at"] > CACHE_SECONDS or not _cache["rows"]:
        _cache.update(at=time.time(), rows=list(set_rows(cur).values()))
    return _cache["rows"]


@bp.route("/sets/list")
@limited("120 per minute;5000 per day")
def sets_list():
    words = words_of(request.args.get("q"))
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        rows = [dict(r) for r in cached_set_rows(cur)]
        for w in words:
            rows = [r for r in rows if w in (r["name"] or "").lower() or w in r["slug"]]
        # newest first when we know the date; sets with no date after them, A to Z
        rows.sort(key=lambda r: ((r["released"] is None), "" if r["released"] is None else _neg(r["released"]),
                                 (r["name"] or "").lower(), r["slug"]))
        return {"total": len(rows), "sets": rows, "dated": sum(1 for r in rows if r["released"])}
    except Exception:
        return {"error": ctx["server_error"]("sets_list")}, 500
    finally:
        conn.close()


def _neg(day):
    """Sort key that puts later dates first: invert each digit (ISO dates compare as text)."""
    return "".join(str(9 - int(c)) if c.isdigit() else c for c in day)


def order_by(sort, words):
    """(ORDER BY text, extra params). Always ends with poketrace_id so the order is total."""
    params = []
    if sort == "selling":
        return f"sale_count DESC, {NUMBER_KEY}, poketrace_id", params
    if sort == "price_high":
        return f"(NOT {HAS_PRICE}), avg DESC, {NUMBER_KEY}, poketrace_id", params
    if sort == "price_low":
        return f"(NOT {HAS_PRICE}), avg ASC, {NUMBER_KEY}, poketrace_id", params
    if sort == "name":
        return f"name, {NUMBER_KEY}, poketrace_id", params
    if sort == "best" and words:
        # name starts with the word = 3, name contains it = 2, only the number / rarity / printing match = 1
        score = []
        for w in words:
            score.append("(CASE WHEN LOWER(name) LIKE %s THEN 3 WHEN LOWER(name) LIKE %s THEN 2 ELSE 1 END)")
            params += [w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", like(w)]
        return f"({' + '.join(score)}) DESC, {NUMBER_KEY}, poketrace_id", params
    return f"{NUMBER_KEY}, poketrace_id", params


def card_json(r):
    price = num(r["avg"])
    if price is not None and price <= 0:
        price = None
    return {"id": r["poketrace_id"], "name": r["name"], "number": r["card_number"], "rarity": r["rarity"],
            "variant": (r["variant"] or "").replace("_", " ") or None, "image_url": r["image_url"],
            "price": price, "sale_count": r["sale_count"] or 0}


@bp.route("/sets/<slug>/cards")
@limited("120 per minute;5000 per day")
def set_cards(slug):
    slug = slug[:100]
    words = words_of(request.args.get("q"))
    sort = request.args.get("sort") or ("best" if words else "number")
    if sort not in SORTS:
        return {"error": "Unknown sort. Use one of: " + ", ".join(SORTS)}, 400
    try:
        limit = max(1, min(int(request.args.get("limit") or PAGE), MAX_PAGE))
        offset = max(0, int(request.args.get("offset") or 0))
    except ValueError:
        return {"error": "limit and offset must be whole numbers."}, 400
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        row = one_set(cur, slug)
        if row is None:
            return {"error": "Set not found."}, 404
        slug = row["slug"]
        where, args = ["set_slug = %s"], [slug]
        for w in words:
            where.append("(LOWER(name) LIKE %s OR LOWER(card_number) LIKE %s OR LOWER(rarity) LIKE %s OR LOWER(variant) LIKE %s)")
            args += [like(w)] * 4
        cur.execute("SELECT COUNT(*) AS n FROM market_cards WHERE " + " AND ".join(where), args)
        total = cur.fetchone()["n"]
        order, order_args = order_by(sort, words)
        cur.execute("SELECT poketrace_id, name, card_number, rarity, variant, image_url, avg, sale_count FROM market_cards WHERE "
                    + " AND ".join(where) + " ORDER BY " + order + " LIMIT %s OFFSET %s", args + order_args + [limit, offset])
        cards = [card_json(r) for r in cur.fetchall()]
        return {"set": {k: row.get(k) for k in ("slug", "name", "cards", "printings", "sealed", "sealed_slug", "released")},
                "sort": sort, "q": " ".join(words), "total": total, "offset": offset, "limit": limit,
                "has_more": offset + len(cards) < total, "cards": cards}
    except Exception:
        return {"error": ctx["server_error"]("set_cards")}, 500
    finally:
        conn.close()
