"""Sweep tracked sets from PokeTrace into market_cards for the discovery feed."""
import os
import time
import requests
import mysql.connector
import pt_alert
import sealed_store
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("POKETRACE_API_KEY")
BASE = "https://api.poketrace.com/v1"
TIMEOUT = 60
MAX_RETRIES = 3
RETRY_PAUSE = 300          # seconds to wait before the second try at sets that stopped early
FIRST_PAGE = ""            # "failed on the very first page" (a real cursor is never empty)

db_config = {
    "host": os.getenv("DB_HOST", "localhost"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "database": os.getenv("DB_NAME", "pokemarket"),
}


def fetch_page(params, headers):
    """GET /cards with retries. Returns response body dict, or None if it kept failing."""
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = requests.get(f"{BASE}/cards", headers=headers, params=params, timeout=TIMEOUT)
            pt_alert.note(r)
            if r.status_code == 200:
                return r.json()
            print(f"    HTTP {r.status_code}: {r.text[:100]}")
        except requests.exceptions.RequestException as e:
            print(f"    attempt {attempt}/{MAX_RETRIES} failed: {type(e).__name__}")
        if attempt < MAX_RETRIES:
            time.sleep(3 * attempt)  # back off: 3s, 6s
    return None


def nm_prices(card):
    """TCGPlayer NEAR_MINT price block, or None."""
    prices = card.get("prices") or {}
    tcg = prices.get("tcgplayer") or {}
    return tcg.get("NEAR_MINT")


def sweep_set(cursor, conn, headers, slug, cursor_token, snapshots, stats):
    """Save every priced card of one set, starting at cursor_token (None = first page).
    Returns None when the set is finished, or the cursor of the page that kept failing."""
    set_count = 0
    print(f"[{slug}]" + (" (resuming)" if cursor_token else ""))

    while True:
        params = {"set": slug, "market": "US", "limit": 20}
        if cursor_token:
            params["cursor"] = cursor_token

        body = fetch_page(params, headers)
        stats["requests"] += 1

        if body is None:
            print(f"    giving up on this page for now")
            return cursor_token or FIRST_PAGE

        cards = body.get("data", []) or []

        for card in cards:
            if stats.get("sealed") and sealed_store.is_sealed_card(card):
                # Boxes, bundles and tins come in the same pages: keep them in their own tables (migration 013)
                row = sealed_store.row_from_poketrace(card, slug)
                if row:
                    sealed_store.save(cursor, row)
                    stats["sealed_saved"] = stats.get("sealed_saved", 0) + 1
                continue
            nm = nm_prices(card)
            if not nm:
                continue

            # Store the card's OWN set slug (PokeTrace renames sets; the slug we asked with can be an
            # old one), fix it on rows saved earlier, and stamp last_synced every time: an automatic
            # "on update" timestamp only moves when a value changes, so a card with steady prices
            # would otherwise look stale.
            tcg_id = (card.get("refs") or {}).get("tcgplayerId")
            cursor.execute("""
                INSERT INTO market_cards
                  (poketrace_id, name, set_slug, set_name, card_number, rarity, image_url,
                   avg, avg1d, avg7d, avg30d, median7d, sale_count, trend, last_synced""" + (
                ", tcgplayer_id, tcgplayer_match, variant" if stats["tcg"] else "") + """)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW()""" + (
                ", %s, %s, %s" if stats["tcg"] else "") + """)
                ON DUPLICATE KEY UPDATE
                  name=VALUES(name), set_slug=VALUES(set_slug), set_name=VALUES(set_name),
                  card_number=VALUES(card_number), rarity=VALUES(rarity), image_url=VALUES(image_url),
                  avg=VALUES(avg), avg1d=VALUES(avg1d), avg7d=VALUES(avg7d),
                  avg30d=VALUES(avg30d), median7d=VALUES(median7d),
                  sale_count=VALUES(sale_count), trend=VALUES(trend), last_synced=NOW()""" + (
                # PokeTrace's own id is exact: it replaces a name-based match from tcgcsv_sync.py. Keep an older id if PokeTrace sent none.
                """, tcgplayer_match=IF(VALUES(tcgplayer_id) IS NULL, tcgplayer_match, 'poketrace'),
                  tcgplayer_id=COALESCE(VALUES(tcgplayer_id), tcgplayer_id), variant=VALUES(variant)"""
                if stats["tcg"] else ""), (
                card.get("id"),
                card.get("name"),
                (card.get("set") or {}).get("slug") or slug,
                (card.get("set") or {}).get("name"),
                card.get("cardNumber"),
                card.get("rarity"),
                card.get("image"),
                nm.get("avg"),
                nm.get("avg1d"),
                nm.get("avg7d"),
                nm.get("avg30d"),
                nm.get("median7d"),
                nm.get("saleCount") or 0,
                nm.get("trend"),
            ) + ((int(tcg_id) if tcg_id else None, "poketrace" if tcg_id else None, card.get("variant")) if stats["tcg"] else ()))
            if snapshots:
                # PokeTrace's sale count is a lifetime total; one snapshot a day lets us subtract
                cursor.execute("""
                    INSERT INTO market_card_sales_daily (poketrace_id, day, sale_count)
                    VALUES (%s, CURDATE(), %s) ON DUPLICATE KEY UPDATE sale_count = VALUES(sale_count)
                """, (card.get("id"), nm.get("saleCount") or 0))
            set_count += 1
            stats["cards"] += 1

        conn.commit()
        print(f"    page done — {set_count} priced so far")

        pagination = body.get("pagination") or {}
        if pagination.get("hasMore") and pagination.get("nextCursor"):
            cursor_token = pagination["nextCursor"]
            time.sleep(0.5)
        else:
            print(f"  → {set_count} priced cards\n")
            return None


def mark_swept(cursor, conn, slug):
    cursor.execute("UPDATE tracked_sets SET last_swept = NOW() WHERE slug = %s", (slug,))
    conn.commit()


def sweep():
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)

    # Daily sale-count snapshots for "Most sold (30 days)", once migration 006 has created the table
    cursor.execute("""SELECT COUNT(*) AS n FROM information_schema.tables
                      WHERE table_schema = DATABASE() AND table_name = 'market_card_sales_daily'""")
    snapshots = cursor.fetchone()["n"] > 0

    # TCGplayer id + printing for the TCGplayer price sync, once migration 007 has added the columns
    cursor.execute("""SELECT COUNT(*) AS n FROM information_schema.columns
                      WHERE table_schema = DATABASE() AND table_name = 'market_cards' AND column_name = 'tcgplayer_id'""")
    tcg_columns = cursor.fetchone()["n"] > 0

    # Sealed products (boxes, bundles, tins) once migration 013 has created their tables
    sealed = sealed_store.tables_ready(cursor)

    cursor.execute("SELECT slug, name FROM tracked_sets WHERE active = 1 AND (last_swept IS NULL OR last_swept < NOW() - INTERVAL 20 HOUR)")
    sets = cursor.fetchall()
    print(f"Sweeping {len(sets)} sets...\n")

    headers = {"X-API-Key": API_KEY}
    stats = {"cards": 0, "requests": 0, "tcg": tcg_columns, "sealed": sealed, "sealed_saved": 0}
    failed = []                                   # (slug, cursor of the page that failed)

    for s in sets:
        stopped_at = sweep_set(cursor, conn, headers, s["slug"], None, snapshots, stats)
        if stopped_at is None:
            mark_swept(cursor, conn, s["slug"])
        else:
            failed.append((s["slug"], stopped_at))

    # Second chance: a failed page used to drop the REST of its set for the night (and the set was still
    # stamped as swept). Outages at PokeTrace are usually short, so wait, then resume each of those sets
    # from the exact page that failed. Sets that still fail stay unstamped, so a re-run picks them up.
    recovered = 0
    if failed:
        print(f"{len(failed)} set(s) stopped early; retrying them from where they stopped in {RETRY_PAUSE // 60} minutes...\n")
        time.sleep(RETRY_PAUSE)
        still = []
        for slug, page_cursor in failed:
            stopped_at = sweep_set(cursor, conn, headers, slug, page_cursor, snapshots, stats)
            if stopped_at is None:
                mark_swept(cursor, conn, slug)
                recovered += 1
            else:
                still.append(slug)
        failed = still

    if snapshots:
        cursor.execute("DELETE FROM market_card_sales_daily WHERE day < CURDATE() - INTERVAL 40 DAY")
        conn.commit()
    cursor.close()
    conn.close()
    if recovered:
        print(f"Recovered {recovered} set(s) on the second try.")
    if failed:
        print(f"Not finished (not stamped, a re-run picks them up): {', '.join(failed)}")
    # This line's format is read by agents/ops_report.py; "failed pages" = sets still unfinished after the retry
    if sealed:
        print(f"Sealed products saved: {stats['sealed_saved']}.")
    print(f"Done. {stats['cards']} cards saved, {stats['requests']} requests, {len(failed)} failed pages.")


if __name__ == "__main__":
    os.umask(0o077)    # files this job writes are readable by their owner only
    sweep()
