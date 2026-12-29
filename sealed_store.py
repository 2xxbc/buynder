"""Sealed products (booster boxes, ETBs, bundles...): shared helpers for the nightly sweep and the TCGCSV loader.

Tables: sealed_products, sealed_price_history, sealed_holdings (migration 013). Every function here is safe to call
before that migration: tables_ready() says whether the tables exist, and callers skip sealed work when they do not.
The shared key is the TCGplayer product id: PokeTrace sends it as refs.tcgplayerId and TCGCSV calls it productId.
Prices are never invented: a product without a price keeps price NULL and the site says "no price yet".
"""
import re

# First match wins, so the longer names come before the shorter ones ("booster box case" before "booster box").
FAMILIES = [
    ("booster_bundle_case", r"bundle case"),
    ("booster_box_case", r"booster box case|display case|\bcase\b"),
    ("half_booster_box", r"half booster box"),
    ("booster_box", r"booster box|display\b"),
    ("elite_trainer_box", r"elite trainer box|\betb\b"),
    ("booster_bundle", r"booster bundle"),
    ("booster_pack", r"booster pack"),
    ("blister", r"blister"),
    ("tin", r"\btin\b"),
    ("collection_box", r"collection|premium|box set|\bbox\b|chest"),
    ("build_battle", r"build (and|&) battle|prerelease|academy"),
    ("deck", r"theme deck|starter deck|battle deck|deck\b"),
    ("binder_accessory", r"binder|sleeves|deck box|playmat|portfolio"),
    ("booster_pack", r"\bpack\b"),
    ("booster_bundle", r"\bbundle\b"),
]


def family_of(name, product_family=None):
    """PokeTrace's own productFamily when it sent one, otherwise a guess from the name."""
    if product_family:
        return str(product_family)[:40]
    low = (name or "").lower()
    for fam, pattern in FAMILIES:
        if re.search(pattern, low):
            return fam
    return "other"


def tables_ready(cursor):
    """True when migration 013 has run. Works with plain and dictionary cursors."""
    cursor.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() "
                   "AND table_name IN ('sealed_products', 'sealed_price_history')")
    row = cursor.fetchone()
    n = row["n"] if isinstance(row, dict) else row[0]
    return n == 2


def is_sealed_card(card):
    """A PokeTrace /cards item that is a sealed product."""
    return str(card.get("productType") or "").lower() == "sealed"


def _block(card, source):
    """The UNOPENED price block of one source (tcgplayer / ebay), or None."""
    blocks = ((card.get("prices") or {}).get(source) or {})
    return blocks.get("UNOPENED") or (next(iter(blocks.values())) if blocks else None)


def row_from_poketrace(card, slug=None):
    """Our row for a PokeTrace sealed item, or None when it cannot be keyed (no TCGplayer id)."""
    tcg = (card.get("refs") or {}).get("tcgplayerId")
    try:
        tcg = int(tcg)
    except (TypeError, ValueError):
        return None
    block, source = _block(card, "tcgplayer"), "tcgplayer"
    if not block or block.get("avg") is None:
        block, source = _block(card, "ebay"), "ebay"
    block = block or {}
    price = block.get("avg")
    cset = card.get("set") or {}
    return {"tcgplayer_id": tcg, "poketrace_id": card.get("id"), "name": card.get("name"),
            "set_slug": cset.get("slug") or slug, "set_name": cset.get("name"),
            "family": family_of(card.get("name"), card.get("productFamily")), "image_url": card.get("image"),
            "price": price, "avg7d": block.get("avg7d"), "avg30d": block.get("avg30d"),
            "sale_count": int(block.get("saleCount") or 0), "price_source": source if price is not None else None}


def row_from_tcgcsv(product, price_row, set_slug=None, set_name=None):
    """Our row for a TCGCSV non-card product. price_row is its prices entry (or None)."""
    market = (price_row or {}).get("marketPrice")
    return {"tcgplayer_id": int(product["productId"]), "poketrace_id": None, "name": product.get("name"),
            "set_slug": set_slug, "set_name": set_name, "family": family_of(product.get("name")),
            "image_url": product.get("imageUrl"), "price": market, "avg7d": None, "avg30d": None, "sale_count": 0,
            "price_source": "tcgcsv" if market is not None else None}


UPSERT = """
    INSERT INTO sealed_products (tcgplayer_id, poketrace_id, name, set_slug, set_name, family, image_url,
                                 price, avg7d, avg30d, sale_count, price_source, last_synced)
    VALUES (%(tcgplayer_id)s, %(poketrace_id)s, %(name)s, %(set_slug)s, %(set_name)s, %(family)s, %(image_url)s,
            %(price)s, %(avg7d)s, %(avg30d)s, %(sale_count)s, %(price_source)s, NOW())
    ON DUPLICATE KEY UPDATE
        poketrace_id = COALESCE(VALUES(poketrace_id), poketrace_id),
        name = VALUES(name), set_slug = COALESCE(VALUES(set_slug), set_slug), set_name = COALESCE(VALUES(set_name), set_name),
        family = VALUES(family), image_url = COALESCE(VALUES(image_url), image_url),
        price = IF(VALUES(price) IS NULL, price, VALUES(price)),
        avg7d = IF(VALUES(price) IS NULL, avg7d, VALUES(avg7d)), avg30d = IF(VALUES(price) IS NULL, avg30d, VALUES(avg30d)),
        sale_count = IF(VALUES(sale_count) > 0, VALUES(sale_count), sale_count),
        price_source = IF(VALUES(price) IS NULL, price_source, VALUES(price_source)), last_synced = NOW()"""


def save(cursor, row, day_sql="CURDATE()"):
    """Insert or refresh one product and today's price point. A TCGCSV row never overwrites a fresher PokeTrace
    price from today with an older source (PokeTrace rows win on the same day)."""
    cursor.execute(UPSERT, row)
    if row["price"] is None:
        return
    cursor.execute("SELECT id FROM sealed_products WHERE tcgplayer_id = %s", (row["tcgplayer_id"],))
    got = cursor.fetchone()
    sid = got["id"] if isinstance(got, dict) else got[0]
    if row["price_source"] == "tcgcsv":
        cursor.execute(f"INSERT IGNORE INTO sealed_price_history (sealed_id, day, price, source) VALUES (%s, {day_sql}, %s, %s)",
                       (sid, row["price"], row["price_source"]))
    else:
        cursor.execute(f"INSERT INTO sealed_price_history (sealed_id, day, price, source) VALUES (%s, {day_sql}, %s, %s) "
                       "ON DUPLICATE KEY UPDATE price = VALUES(price), source = VALUES(source)", (sid, row["price"], row["price_source"]))
