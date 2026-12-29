#!/usr/bin/env python3
"""Download reference pictures of SEALED products (boxes, ETBs, bundles, tins) into ~/buynder-ml/cache/sealed/.

Source: TCGCSV (https://tcgcsv.com, free), the same list load_sealed.py reads: the product's imageUrl (the 400 px
TCGplayer picture). Files are named by TCGplayer product id: cache/sealed/<tcgplayer_id>.img. Only sets we track.
Polite: a User-Agent that names us, at most 6 downloads a second, resume-safe (existing files are skipped).
Nothing here touches the card index: the sealed pictures stay in their own folder until the scanner step uses them.

  venv/bin/python ml/fetch_sealed_references.py [--limit N] [--rate 6] [--dry-run]
"""
import argparse
import os
import sys
import threading
import time

import requests

ML_DIR = os.environ.get("BUYNDER_ML_DIR") or os.path.expanduser("~/buynder-ml")
FOLDER = os.path.join(ML_DIR, "cache", "sealed")
UA = "BuynderReferenceFetcher/1.0 (personal card-price project; polite, 6 requests/second)"
MAX_BYTES = 6_000_000


def big_picture(url):
    """TCGplayer's list gives the 200 px picture; the same name with 400w is the one the scanner uses."""
    return (url or "").replace("_200w.", "_400w.")


class Limiter:
    def __init__(self, per_second):
        self.gap, self.lock, self.next = 1.0 / per_second, threading.Lock(), 0.0

    def wait(self):
        with self.lock:
            now = time.time()
            self.next = max(self.next, now) + self.gap
            delay = self.next - self.gap - now
        if delay > 0:
            time.sleep(delay)


def sealed_pictures():
    """[(tcgplayer_id, picture url)] for every sealed product in the sets we track."""
    sys.path.insert(0, os.environ.get("BUYNDER_APP_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import mysql.connector
    import load_sealed
    import tcgcsv_sync as t
    conn = mysql.connector.connect(**t.db_config)
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT DISTINCT set_name FROM market_cards")
    ours = {t.norm_set(r["set_name"]) for r in cur.fetchall()}
    conn.close()
    out = {}
    for g in (t.get("/tcgplayer/%d/groups" % t.CATEGORY) or {}).get("results") or []:
        if t.norm_set(g["name"]) not in ours:
            continue
        for p in (t.get("/tcgplayer/%d/%d/products" % (t.CATEGORY, g["groupId"])) or {}).get("results") or []:
            if load_sealed.is_sealed_product(p) and p.get("imageUrl"):
                out[int(p["productId"])] = big_picture(p["imageUrl"])
    return sorted(out.items())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--rate", type=float, default=6.0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    os.makedirs(FOLDER, exist_ok=True)
    rows = sealed_pictures()
    todo = [(i, u) for i, u in rows if not os.path.exists(os.path.join(FOLDER, f"{i}.img"))]
    if args.limit:
        todo = todo[:args.limit]
    print(f"{len(rows)} sealed pictures known, {len(todo)} to download", flush=True)
    if args.dry_run:
        return
    lim, session, got, failed = Limiter(args.rate), requests.Session(), 0, 0
    session.headers["User-Agent"] = UA
    for n, (pid, url) in enumerate(todo, 1):
        lim.wait()
        try:
            r = session.get(url, timeout=20)
            if r.status_code == 200 and r.content and len(r.content) <= MAX_BYTES:
                with open(os.path.join(FOLDER, f"{pid}.img"), "wb") as f:
                    f.write(r.content)
                got += 1
            else:
                failed += 1
        except requests.RequestException:
            failed += 1
        if n % 500 == 0:
            print(f"  {n}/{len(todo)} (failed {failed})", flush=True)
    print(f"done: {got} downloaded, {failed} failed", flush=True)


if __name__ == "__main__":
    main()
