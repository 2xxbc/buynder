"""Load sealed products (boxes, bundles, tins...) from TCGCSV (https://tcgcsv.com, free) into the sealed tables.

Run:  venv/bin/python load_sealed.py            (read-only report: counts by kind, examples, nothing written)
      venv/bin/python load_sealed.py --apply    (writes; needs migration 013 and the owner's go-ahead)
Requests: 1 groups list + 2 per set we track (products, prices): about 460, ~100 ms apart, far under TCGCSV's
10,000/day, never from the browser. Only sets we already track are read. A TCGCSV product is "sealed" when it has no
card Number; code cards are skipped. A product without a price is saved with no price (never a guess).
The nightly PokeTrace sweep then adds history and upgrades prices for the same products (same TCGplayer id).
"""
import argparse
import collections
import re
import sys

import os
import mysql.connector

import sealed_store
import tcgcsv_sync as t


def is_sealed_product(product):
    if t.product_number(product):
        return False
    name = (product.get("name") or "").lower()
    if "code card" in name or "online code" in name or re.search(r"\benergy\b", name):
        return False
    return sealed_store.family_of(name) != "other"      # unnumbered single cards (energies, promos) have no box words


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    conn = mysql.connector.connect(**t.db_config)
    cur = conn.cursor(dictionary=True)
    ready = sealed_store.tables_ready(cur)
    if args.apply and not ready:
        sys.exit("Migration 013 hasn't run (the database script in db/ with db/migrations/013_sealed_products.sql). Nothing written.")
    cur.execute("SELECT DISTINCT set_slug, set_name FROM market_cards")
    ours = {}
    for r in cur.fetchall():
        ours.setdefault(t.norm_set(r["set_name"]), (r["set_slug"], r["set_name"]))
    cur.execute("SELECT slug, name FROM tracked_sets WHERE active = 1")
    for r in cur.fetchall():
        ours.setdefault(t.norm_set(r["name"]), (r["slug"], r["name"]))
    groups = (t.get("/tcgplayer/%d/groups" % t.CATEGORY) or {}).get("results") or []
    if not groups:
        sys.exit("TCGCSV groups unreachable; nothing done.")
    rows, no_price, requests_made = [], 0, 1
    by_family = collections.Counter()
    for g in groups:
        mine = ours.get(t.norm_set(g["name"]))
        if not mine:
            continue
        products = (t.get("/tcgplayer/%d/%d/products" % (t.CATEGORY, g["groupId"])) or {}).get("results") or []
        prices = (t.get("/tcgplayer/%d/%d/prices" % (t.CATEGORY, g["groupId"])) or {}).get("results") or []
        requests_made += 2
        by_id = {}
        for p in prices:
            if p.get("marketPrice") is not None and (p["productId"] not in by_id or p.get("subTypeName") == "Normal"):
                by_id[p["productId"]] = p
        for p in products:
            if is_sealed_product(p):
                row = sealed_store.row_from_tcgcsv(p, by_id.get(p["productId"]), mine[0], mine[1])
                rows.append(row)
                by_family[row["family"]] += 1
                no_price += row["price"] is None
    if args.apply:
        for row in rows:
            sealed_store.save(cur, row)
        conn.commit()
    print(f"{'APPLIED' if args.apply else 'DRY RUN (nothing written)'}  {requests_made} TCGCSV requests, {len(rows)} sealed products, "
          f"{no_price} without a price")
    print("By kind:", ", ".join(f"{k} {v}" for k, v in by_family.most_common()))
    for row in rows[:6]:
        print(f"  {row['set_name']}: {row['name']} [{row['family']}] ${row['price']}")
    conn.close()


if __name__ == "__main__":
    os.umask(0o077)    # files this job writes are readable by their owner only
    main()
