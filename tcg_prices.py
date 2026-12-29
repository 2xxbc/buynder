"""TCGplayer Market prices (from TCGCSV, see tcgcsv_sync.py) for the card page, lists and collection values.

TCGCSV gives one price per printing and no per-condition prices, so:
  - the card page headline and the lists show "TCGplayer Market" for the card's printing, with its date;
  - Near Mint collection items are valued at it; other conditions use PokeTrace's honest condition price and fall
    back to it, clearly marked "market (NM)".
Everything here works without migration 007: no table means no TCGplayer price, and the app behaves as before.
"""
MAX_AGE_DAYS = 3          # a price fetched longer ago than this is not used for values (the nightly sync stopped)
SHOW_AGE_DAYS = 7         # the card page still shows it (with its date) for a week

# The printing to show for one saved/tracked card: its own printing (PokeTrace's variant, 'Reverse_Holofoil' ->
# 'Reverse Holofoil'), else Normal, else Holofoil, else the highest-priced one.
PRINTING_ORDER = ("(tp.sub_type = REPLACE(mc.variant, '_', ' ')) DESC, (tp.sub_type = 'Normal') DESC, "
                  "(tp.sub_type = 'Holofoil') DESC, tp.market_price DESC")


def table_ready(cursor):
    cursor.execute("""SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_schema = DATABASE()
                      AND table_name = 'market_cards' AND column_name = 'tcgplayer_id'""")
    return cursor.fetchone()["n"] > 0


def market_sql(product_col, days=MAX_AGE_DAYS):
    """A SELECT column 'tcg_market': TCGplayer Market for the saved card whose products.id is product_col."""
    return (f"(SELECT tp.market_price FROM products pp "
            f"JOIN market_cards mc ON mc.poketrace_id = pp.poketrace_id "
            f"JOIN tcgplayer_prices tp ON tp.tcg_product_id = mc.tcgplayer_id "
            f"WHERE pp.id = {product_col} AND tp.market_price IS NOT NULL AND tp.fetched_at >= NOW() - INTERVAL {int(days)} DAY "
            f"ORDER BY {PRINTING_ORDER} LIMIT 1) AS tcg_market")


def market_for_card(cursor, poketrace_id, days=MAX_AGE_DAYS):
    """TCGplayer Market for one card by its PokeTrace id (the price a Near mint copy is valued at), or None. Same printing and age rule as market_sql."""
    if not poketrace_id or not table_ready(cursor):
        return None
    cursor.execute(f"""SELECT tp.market_price FROM market_cards mc JOIN tcgplayer_prices tp ON tp.tcg_product_id = mc.tcgplayer_id
                       WHERE mc.poketrace_id = %s AND tp.market_price IS NOT NULL AND tp.fetched_at >= NOW() - INTERVAL {int(days)} DAY
                       ORDER BY {PRINTING_ORDER} LIMIT 1""", (poketrace_id,))
    row = cursor.fetchone()
    value = (row["market_price"] if isinstance(row, dict) else row[0]) if row else None
    return None if value is None else float(value)


def _price(row):
    return {"market": float(row["market_price"]) if row["market_price"] is not None else None,
            "low": float(row["low_price"]) if row["low_price"] is not None else None,
            "mid": float(row["mid_price"]) if row["mid_price"] is not None else None,
            "high": float(row["high_price"]) if row["high_price"] is not None else None,
            "printing": row["sub_type"], "date": row["price_date"].isoformat() if hasattr(row["price_date"], "isoformat") else str(row["price_date"])}


def card_headline(cursor, poketrace_id):
    """For the card page: {'source', 'url', market/low/mid/high, 'printing', 'date', 'printings': [...all]} or None."""
    if not table_ready(cursor):
        return None
    cursor.execute(f"""
        SELECT tp.tcg_product_id, tp.sub_type, tp.low_price, tp.mid_price, tp.high_price, tp.market_price, tp.price_date,
               (tp.sub_type = REPLACE(mc.variant, '_', ' ')) AS is_own
        FROM market_cards mc JOIN tcgplayer_prices tp ON tp.tcg_product_id = mc.tcgplayer_id
        WHERE mc.poketrace_id = %s AND tp.market_price IS NOT NULL AND tp.fetched_at >= NOW() - INTERVAL {SHOW_AGE_DAYS} DAY
        ORDER BY {PRINTING_ORDER}""", (poketrace_id,))
    rows = cursor.fetchall()
    if not rows:
        return None
    best = _price(rows[0])
    best.update(source="TCGplayer", url=f"https://www.tcgplayer.com/product/{rows[0]['tcg_product_id']}",
                printings=[_price(r) for r in rows])
    return best


def overlay(cursor, cards):
    """For lists of dicts with poketrace_id and price: show TCGplayer Market when we have one (price_source says which)."""
    ids = [c["poketrace_id"] for c in cards if c.get("poketrace_id")]
    if not ids or not table_ready(cursor):
        return cards
    marks = ",".join(["%s"] * len(ids))
    cursor.execute(f"""
        SELECT mc.poketrace_id, tp.market_price FROM market_cards mc
        JOIN tcgplayer_prices tp ON tp.tcg_product_id = mc.tcgplayer_id
        WHERE mc.poketrace_id IN ({marks}) AND tp.market_price IS NOT NULL AND tp.fetched_at >= NOW() - INTERVAL {MAX_AGE_DAYS} DAY
        ORDER BY {PRINTING_ORDER}""", ids)
    best = {}
    for r in cursor.fetchall():
        best.setdefault(r["poketrace_id"], float(r["market_price"]))      # first row per card = its best printing
    for c in cards:
        if c.get("poketrace_id") in best:
            c["price"], c["price_source"] = best[c["poketrace_id"]], "TCGplayer Market"
        else:
            c.setdefault("price_source", "PokeTrace")
    return cards
