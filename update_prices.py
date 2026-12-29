"""
Daily price updater for PokeMarket Tracker — PokeTrace edition.

For every card with a poketrace_id:
  - Fetches fresh card detail (current price + stats) from PokeTrace
  - Fetches fresh price history (period=7d is enough since we already have backfill)
  - Merges new daily points into poketrace_history (dedupe by date)
  - Refreshes poketrace_stats
  - After migration 001: stores an honest price per condition in product_condition_prices (price_rules.py:
    a price only counts with a real sale in the last 30 days). Near Mint comes from the history fetched
    anyway; each OTHER condition someone owns costs 1 more request (period=all, limit=60, like the card page)
  - Appends current price to legacy price_history table

PokeTrace requests: 2 per saved card, plus 1 per (card, non-Near-Mint condition in someone's collection).

Runs once per day. Cron: 0 5 * * *
"""
import os
import json
import time
import requests
import mysql.connector
from datetime import datetime, timezone
from dotenv import load_dotenv

import pt_alert
import tcg_prices
from price_rules import condition_summary, store_condition_rows, store_sign_rows

load_dotenv()
os.umask(0o077)    # files this job writes are readable by their owner only

API_KEY = os.getenv("POKETRACE_API_KEY")
BASE = "https://api.poketrace.com/v1"

db_config = {
    "host": os.getenv("DB_HOST"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "database": os.getenv("DB_NAME")
}

if not API_KEY:
    print(f"[{datetime.now().isoformat()}] ERROR: POKETRACE_API_KEY not configured")
    exit(1)


def call(path, params=None):
    """GET with delay to respect the 1-per-2s burst limit."""
    time.sleep(2.5)
    r = requests.get(
        f"{BASE}{path}",
        headers={"X-API-Key": API_KEY},
        params=params,
        timeout=15
    )
    pt_alert.note(r)
    return r


def fetch_card_detail(poketrace_id):
    """Returns the card detail dict or None."""
    r = call(f"/cards/{poketrace_id}")
    if not r.ok:
        return None
    return r.json().get("data")


def fetch_recent_history(poketrace_id, period="7d", condition="NEAR_MINT", limit=365):
    """Returns the list of recent price points from PokeTrace, or None if the request failed."""
    r = call(f"/cards/{poketrace_id}/prices/{condition}/history", params={"period": period, "limit": limit})
    if not r.ok:
        return None
    return r.json().get("data", []) or []


def has_condition_table(cur):
    """True once migration 001_condition_prices.sql has created product_condition_prices."""
    cur.execute("SELECT COUNT(*) AS n FROM information_schema.tables "
                "WHERE table_schema = DATABASE() AND table_name = 'product_condition_prices'")
    return cur.fetchone()["n"] > 0


def owned_conditions(cur):
    """{product_id: {conditions other than Near Mint that are in someone's collection}}."""
    cur.execute("SELECT DISTINCT product_id, card_condition FROM collection "
                "WHERE card_condition IS NOT NULL AND card_condition != 'NEAR_MINT'")
    out = {}
    for r in cur.fetchall():
        out.setdefault(r["product_id"], set()).add(r["card_condition"])
    return out


SIGN_EXTRA_MAX = 300      # most extra PokeTrace requests per night for LP- cards (their Moderately played history); LP+ costs none, see below


def signs_on(cur):
    """True once the LP+/LP- database change (017) has been made."""
    cur.execute("SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'collection' AND column_name = 'condition_sign'")
    has_col = cur.fetchone()["n"] > 0
    cur.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'product_lp_sign_prices'")
    has_table = cur.fetchone()["n"] > 0                     # both answers are read before returning: an unread one breaks the next query
    return has_col and has_table


def owned_signs(cur):
    """{product_id: {"+", "-"}}: the signs someone owns. LP+ needs Near mint (fetched for every card anyway) and Lightly played (fetched because
    that condition is owned): 0 extra requests. LP- also needs Moderately played: 1 extra request unless someone owns that condition too."""
    cur.execute("SELECT DISTINCT product_id, condition_sign FROM collection WHERE condition_sign IS NOT NULL AND card_condition = 'LIGHTLY_PLAYED'")
    out = {}
    for r in cur.fetchall():
        out.setdefault(r["product_id"], set()).add(r["condition_sign"])
    return out


def merge_history(existing, new_points):
    """
    Merge new history points into existing.
    Dedupe by (date, source) so different sources for the same date both survive.
    History can only grow, never shrink.
    """
    by_key = {}
    if existing:
        items = json.loads(existing) if isinstance(existing, str) else existing
        for pt in items:
            date = pt.get("date")
            source = pt.get("source", "unknown")
            if date:
                by_key[(date, source)] = pt
    for pt in (new_points or []):
        date = pt.get("date")
        source = pt.get("source", "unknown")
        if date:
            by_key[(date, source)] = pt  # new value wins on exact (date, source) duplicate
    return sorted(by_key.values(), key=lambda x: x["date"], reverse=True)

def build_stats(card_detail):
    prices = (card_detail.get("prices") or {}).get("tcgplayer") or {}
    nm = prices.get("NEAR_MINT") or {}
    return {
        "tcgplayer_NM_avg1d": nm.get("avg1d"),
        "tcgplayer_NM_avg7d": nm.get("avg7d"),
        "tcgplayer_NM_avg30d": nm.get("avg30d"),
        "tcgplayer_NM_saleCount": nm.get("saleCount"),
        "topPrice": card_detail.get("topPrice"),
        "totalSaleCount": card_detail.get("totalSaleCount"),
        "hasGraded": card_detail.get("hasGraded"),
        "lastUpdated": card_detail.get("lastUpdated"),
        "tier": "NEAR_MINT",
        "source": "tcgplayer",
    }


def update_all_prices():
    conn = mysql.connector.connect(**db_config)
    cur = conn.cursor(dictionary=True)

    cur.execute("""
        SELECT id, name, poketrace_id, poketrace_history, image_url
        FROM products
        WHERE poketrace_id IS NOT NULL AND poketrace_id != ''
    """)
    cards = cur.fetchall()
    conditions_on = has_condition_table(cur)            # False until migration 001 has run
    owned = owned_conditions(cur) if conditions_on else {}
    signs_enabled = conditions_on and signs_on(cur)
    signs = owned_signs(cur) if signs_enabled else {}
    sign_requests = 0
    sign_rows = 0

    print(f"[{datetime.now().isoformat()}] Updating {len(cards)} cards via PokeTrace..."
          f" (condition prices: {'on' if conditions_on else 'off, migration 001 not run'})")
    updated = 0
    failed = 0
    new_points_total = 0
    requests_made = 0
    condition_rows = 0

    for card in cards:
        try:
            detail = fetch_card_detail(card["poketrace_id"])
            requests_made += 1
            if not detail:
                print(f"  ✗ {card['name']}: card detail fetch failed")
                failed += 1
                continue

            prices = (detail.get("prices") or {}).get("tcgplayer") or {}
            nm = prices.get("NEAR_MINT") or {}
            current_price = nm.get("avg")

            new_history = fetch_recent_history(card["poketrace_id"], period="all")
            requests_made += 1

            existing_count = 0
            if card.get("poketrace_history"):
                raw = card["poketrace_history"]
                existing = json.loads(raw) if isinstance(raw, str) else raw
                existing_count = len(existing)

            merged = merge_history(card.get("poketrace_history"), new_history or [])
            added = len(merged) - existing_count
            new_points_total += max(added, 0)

            stats = build_stats(detail)
            new_image = detail.get("image") or ""

            # Update the row — fill in image_url only if it's empty
            cur.execute(
                """UPDATE products
                   SET poketrace_history = %s,
                       poketrace_stats = %s,
                       image_url = COALESCE(NULLIF(image_url, ''), %s)
                   WHERE id = %s""",
                (json.dumps(merged), json.dumps(stats), new_image, card["id"])
            )

            # Honest price per condition: Near Mint from the history above (if it worked), plus each
            # other condition someone owns. A failed request stores nothing (it isn't "no sales").
            if conditions_on:
                histories = {"NEAR_MINT": new_history} if new_history is not None else {}
                wanted = set(owned.get(card["id"], ()))
                card_signs = signs.get(card["id"], set())
                if "-" in card_signs:
                    wanted |= {"LIGHTLY_PLAYED", "MODERATELY_PLAYED"}
                if "+" in card_signs:
                    wanted.add("LIGHTLY_PLAYED")
                for cond in sorted(wanted):
                    extra = cond not in owned.get(card["id"], ())      # only fetched for a minus: counted separately and capped
                    if extra and sign_requests >= SIGN_EXTRA_MAX:
                        continue
                    points = fetch_recent_history(card["poketrace_id"], period="all", condition=cond, limit=60)
                    requests_made += 1
                    sign_requests += 1 if extra else 0
                    if points is not None:
                        histories[cond] = points
                summary = condition_summary(detail, histories, datetime.now(timezone.utc).date())
                condition_rows += store_condition_rows(cur, card["id"], summary, list(histories))
                if card_signs:
                    sign_rows += store_sign_rows(cur, card["id"], sorted(card_signs), summary, datetime.now(timezone.utc).date(),
                                                 nm_market=tcg_prices.market_for_card(cur, card["poketrace_id"]))   # from our own tables: no request

            # Legacy: append current price to price_history table too
            if current_price:
                cur.execute(
                    "INSERT INTO price_history (product_id, price) VALUES (%s, %s)",
                    (card["id"], float(current_price))
                )

            price_str = f"${current_price}" if current_price else "no price"
            print(f"  ✓ {card['name']}: {price_str} (history: {len(merged)} pts, +{added} new)")
            updated += 1
        except Exception as e:
            print(f"  ✗ {card['name']}: {e}")
            failed += 1

    conn.commit()
    cur.close()
    conn.close()
    print(f"\nDone. Updated: {updated}, Failed: {failed}, New history points: {new_points_total}, "
          f"PokeTrace requests: {requests_made}, condition prices stored: {condition_rows}, "
          f"plus/minus prices stored: {sign_rows} (extra requests for them: {sign_requests})")


if __name__ == "__main__":
    update_all_prices()