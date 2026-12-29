"""Nightly TCGplayer price sync from TCGCSV (https://tcgcsv.com), Pokemon = category 3.

Run after 20:30 UTC (TCGCSV updates around 20:00 UTC):  venv/bin/python tcgcsv_sync.py [--apply] [--force]
Without --apply it only reads (TCGCSV and our market_cards) and prints the match report; nothing is written.

Requests: 1 (last-updated) + 1 (groups) + 1 prices request per set + 1 products request per set that still has
unmatched cards. About 450 on the first run, ~230 after that: far under TCGCSV's 10,000/day. ~100 ms apart, with a
User-Agent that names us. Never called from the browser.

Matching: PokeTrace's refs.tcgplayerId (stored by the 3 AM sweep) is exact. Cards without one are matched by set
(TCGCSV group name) + card number + name; ambiguous matches are left unmatched, never guessed.
"""
import argparse
import json
import os
import re
import sys
import time
import requests
import mysql.connector
from dotenv import load_dotenv

load_dotenv()

BASE = "https://tcgcsv.com"
CATEGORY = 3
UA = "BuynderPriceSync/1.0 (+https://buyndermarket.com)"
PAUSE = 0.1
STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tcgcsv_last_updated.txt")

db_config = {"host": os.getenv("DB_HOST", "localhost"), "user": os.getenv("DB_USER"),
             "password": os.getenv("DB_PASSWORD"), "database": os.getenv("DB_NAME", "pokemarket")}


def get(path):
    """GET one TCGCSV page. Returns parsed JSON, or None after 3 failed tries."""
    for attempt in range(1, 4):
        try:
            time.sleep(PAUSE)
            r = requests.get(BASE + path, headers={"User-Agent": UA}, timeout=60)
            if r.status_code == 200:
                return r.json() if path.endswith("json") or "last-updated" not in path else r.text
            print(f"    HTTP {r.status_code} on {path}")
        except requests.exceptions.RequestException as e:
            print(f"    attempt {attempt}/3 failed on {path}: {type(e).__name__}")
        time.sleep(3 * attempt)
    return None


# ---------------------------------------------------------------- matching
def norm_set(name):
    """'ME: 30th Celebration' and '30th Celebration' compare equal: drop a leading 'XY1: ' style code, punctuation, case."""
    name = re.sub(r"^[a-z0-9]+: ", "", (name or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", name.replace("&", "and")).strip()


def norm_name(name):
    """Name for comparing: lower case, 'ex' / 'EX' alike, no punctuation. Trailing '(...)' tags are dropped (e.g. '(Cosmos Holo)')."""
    name = re.sub(r"\s*\([^)]*\)\s*$", "", (name or "").lower())
    name = re.sub(r"\s*-\s*\d+(/\d+)?$", "", name)            # TCGplayer sometimes adds ' - 4/102'
    return re.sub(r"[^a-z0-9]+", " ", name.replace("&", "and").replace("é", "e")).strip()


def tag_of(name):
    """The trailing '(...)' tag of a name, normalised ('Charizard (Black Dot Error)' -> 'black dot error'), or '' when there is none."""
    m = re.search(r"\(([^)]*)\)\s*$", (name or "").lower())
    return re.sub(r"[^a-z0-9]+", " ", m.group(1)).strip() if m else ""


def norm_number(num):
    """'001/102' == '1/102'; 'SWSH001' == 'swsh001'. Leading zeros of each digit run are dropped."""
    return re.sub(r"0+(\d)", r"\1", (num or "").strip().lower())


def product_number(product):
    for e in product.get("extendedData") or []:
        if e.get("name") == "Number":
            return e.get("value")
    return None


def match_cards(cards, products):
    """cards: market_cards rows (name, card_number); products: TCGCSV products of the candidate groups.
    Returns ({poketrace_id: tcg product id}, [unmatched cards], [ambiguous cards])."""
    by_number = {}
    for p in products:
        n = product_number(p)
        if n:
            by_number.setdefault(norm_number(n), []).append(p)
    matched, unmatched, ambiguous = {}, [], []
    for c in cards:
        cands = by_number.get(norm_number(c["card_number"]), [])
        if not cands:
            unmatched.append(c)
            continue
        want = norm_name(c["name"])
        exact = [p for p in cands if norm_name(p["name"]) == want or norm_name(p.get("cleanName")) == want]
        close = exact or [p for p in cands if want and (norm_name(p["name"]).startswith(want) or want.startswith(norm_name(p["name"])))]
        if len(close) == 1:
            matched[c["poketrace_id"]] = close[0]["productId"]
        elif len(close) > 1 and len({p["productId"] for p in close}) == 1:
            matched[c["poketrace_id"]] = close[0]["productId"]
        elif close:
            # Several products share name and number (e.g. 'Charizard' and 'Charizard (Black Dot Error)'). Keep only
            # those whose tag equals the card's own tag; one left means no guessing was needed, otherwise leave it.
            same_tag = {p["productId"]: p for p in close if tag_of(p["name"]) == tag_of(c["name"])}
            if len(same_tag) == 1:
                matched[c["poketrace_id"]] = next(iter(same_tag))
            else:
                ambiguous.append(c)
        else:
            unmatched.append(c)
    return matched, unmatched, ambiguous


# ---------------------------------------------------------------- sync
def columns(cursor, table):
    cursor.execute("SELECT column_name AS c FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = %s", (table,))
    return {r["c"] for r in cursor.fetchall()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write to the database (default: read-only report)")
    ap.add_argument("--force", action="store_true", help="run even if TCGCSV hasn't updated since the last run")
    args = ap.parse_args()

    stamp = (get("/last-updated.txt") or "").strip()
    if not stamp:
        sys.exit("TCGCSV last-updated.txt unreachable; nothing done.")
    try:
        last = open(STATE).read().strip()
    except OSError:
        last = ""
    if args.apply and last == stamp and not args.force:
        print(f"TCGCSV hasn't updated since the last run ({stamp}). Nothing to do.")
        return
    price_date = stamp[:10]

    conn = mysql.connector.connect(**db_config)
    cur = conn.cursor(dictionary=True)
    cols = columns(cur, "market_cards")
    cur.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'tcgplayer_prices'")
    have_table = cur.fetchone()["n"] > 0
    if args.apply and not (have_table and "tcgplayer_id" in cols):
        sys.exit("Migration 007 hasn't run (db/migrate.sh db/migrations/007_tcgplayer_prices.sql). Nothing written.")
    has_id = "tcgplayer_id" in cols

    cur.execute("SELECT poketrace_id, name, set_name, set_slug, card_number"
                + (", tcgplayer_id" if has_id else ", NULL AS tcgplayer_id") + " FROM market_cards")
    cards = cur.fetchall()
    groups = (get("/tcgplayer/%d/groups" % CATEGORY) or {}).get("results") or []
    if not groups:
        sys.exit("TCGCSV groups unreachable; nothing done.")
    by_norm = {}
    for g in groups:
        by_norm.setdefault(norm_set(g["name"]), []).append(g)

    by_set = {}
    for c in cards:
        by_set.setdefault(norm_set(c["set_name"]), []).append(c)

    requests_made, rows_written, new_matches = 0, 0, {}
    exact = sum(1 for c in cards if c["tcgplayer_id"])
    no_group = [s for s in by_set if s not in by_norm]
    unmatched_all, ambiguous_all = [], []
    wanted = {c["tcgplayer_id"] for c in cards if c["tcgplayer_id"]}
    group_ids_for = {}
    for sname, set_cards in by_set.items():
        gs = by_norm.get(sname, [])
        todo = [c for c in set_cards if not c["tcgplayer_id"]]
        if todo and gs:
            products = []
            for g in gs:
                products += (get("/tcgplayer/%d/%d/products" % (CATEGORY, g["groupId"])) or {}).get("results") or []
                requests_made += 1
            m, un, amb = match_cards(todo, products)
            new_matches.update(m)
            wanted |= set(m.values())
            unmatched_all += un
            ambiguous_all += amb
        elif todo:
            unmatched_all += todo
        group_ids_for[sname] = [g["groupId"] for g in gs]

    # Prices: one request per group that holds a card we track
    now = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    for g in groups:
        if g["groupId"] not in {gid for ids in group_ids_for.values() for gid in ids}:
            continue
        body = get("/tcgplayer/%d/%d/prices" % (CATEGORY, g["groupId"]))
        requests_made += 1
        if not body:
            print(f"  prices for group {g['groupId']} unreachable; skipped")
            continue
        rows = [(r["productId"], r["subTypeName"], g["groupId"], r.get("lowPrice"), r.get("midPrice"), r.get("highPrice"),
                 r.get("marketPrice"), r.get("directLowPrice"), price_date, now)
                for r in body.get("results") or [] if r["productId"] in wanted and r.get("subTypeName")]
        if args.apply and rows:
            cur.executemany("""INSERT INTO tcgplayer_prices (tcg_product_id, sub_type, group_id, low_price, mid_price, high_price,
                               market_price, direct_low, price_date, fetched_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                               ON DUPLICATE KEY UPDATE group_id=VALUES(group_id), low_price=VALUES(low_price), mid_price=VALUES(mid_price),
                               high_price=VALUES(high_price), market_price=VALUES(market_price), direct_low=VALUES(direct_low),
                               price_date=VALUES(price_date), fetched_at=VALUES(fetched_at)""", rows)
            conn.commit()
        rows_written += len(rows)

    if args.apply and new_matches:
        cur.executemany("UPDATE market_cards SET tcgplayer_id = %s, tcgplayer_match = 'name' WHERE poketrace_id = %s AND tcgplayer_id IS NULL",
                        [(pid, poke) for poke, pid in new_matches.items()])
        conn.commit()
    if args.apply:
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w") as f:
            f.write(stamp)

    total = len(cards)
    matched_total = exact + len(new_matches)
    print(f"{'APPLIED' if args.apply else 'DRY RUN (nothing written)'}  TCGCSV update {stamp}, {requests_made} TCGCSV requests")
    print(f"Cards {total}: {exact} matched by PokeTrace id, {len(new_matches)} matched by set+number+name, "
          f"{len(ambiguous_all)} ambiguous, {len(unmatched_all)} unmatched  ->  {100 * matched_total / max(total, 1):.1f}% matched")
    print(f"Price rows {'written' if args.apply else 'that would be written'}: {rows_written}")
    if no_group:
        print("Sets with no TCGCSV group:", ", ".join(sorted(no_group))[:300])
    for label, lst in (("unmatched", unmatched_all), ("ambiguous", ambiguous_all)):
        for c in lst[:8]:
            print(f"  {label}: {c['name']} {c['card_number']} ({c['set_name']})")
    conn.close()


if __name__ == "__main__":
    os.umask(0o077)    # files this job writes are readable by their owner only
    main()
