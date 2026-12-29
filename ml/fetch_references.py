#!/usr/bin/env python3
"""Download reference pictures of cards into a local cache OUTSIDE the repo (~/buynder-ml/cache), once.

Allowed, free sources only (no Google Images or other scraping):
  poketrace   the image_url PokeTrace gave us (market_cards.image_url)
  tcgplayer   TCGplayer's product picture for cards matched by tcgcsv_sync.py (market_cards.tcgplayer_id)
  tcgdex      TCGdex (api.tcgdex.net, free open API, English and Japanese): see --tcgdex
Every download is recorded in sources.json: card id -> [{source, url, file}]. Polite: a User-Agent that says what
this is, a global rate limit (default 6 requests/second per source), no retries beyond one.

  venv/bin/python ml/fetch_references.py --source poketrace [--limit N]
  venv/bin/python ml/fetch_references.py --source tcgplayer
Resume-safe: files already in the cache are skipped.
"""
import argparse
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests

ML_DIR = os.environ.get("BUYNDER_ML_DIR") or os.path.expanduser("~/buynder-ml")
CACHE = os.path.join(ML_DIR, "cache")
SOURCES_FILE = os.path.join(ML_DIR, "sources.json")
UA = "BuynderReferenceFetcher/1.0 (personal card-price project; one-time cache build)"
MAX_BYTES = 6_000_000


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


def rows_for(source, limit):
    sys.path.insert(0, os.environ.get("BUYNDER_APP_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import app  # same .env as the site; values never printed
    conn = app.mysql.connector.connect(**app.db_config)
    cur = conn.cursor()
    if source == "poketrace":
        cur.execute("SELECT poketrace_id, image_url FROM market_cards WHERE image_ok = 1 AND image_url IS NOT NULL")
        rows = [(pid, url) for pid, url in cur.fetchall()]
    elif source == "tcgplayer":
        cur.execute("SELECT poketrace_id, tcgplayer_id FROM market_cards WHERE tcgplayer_id IS NOT NULL")
        rows = [(pid, f"https://tcgplayer-cdn.tcgplayer.com/product/{tid}_400w.jpg") for pid, tid in cur.fetchall()]
    else:
        raise SystemExit("unknown source")
    conn.close()
    return rows[:limit] if limit else rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, choices=["poketrace", "tcgplayer"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--rate", type=float, default=6.0)
    args = ap.parse_args()
    folder = os.path.join(CACHE, args.source)
    os.makedirs(folder, exist_ok=True)
    rows = rows_for(args.source, args.limit)
    todo = [(pid, url) for pid, url in rows if not os.path.exists(os.path.join(folder, pid + ".img"))]
    print(f"{len(rows)} cards, {len(rows) - len(todo)} already cached, {len(todo)} to download", flush=True)
    lim, session = Limiter(args.rate), requests.Session()
    session.headers["User-Agent"] = UA
    got, failed, lock = {}, 0, threading.Lock()

    def one(row):
        pid, url = row
        lim.wait()
        try:
            r = session.get(url, timeout=20)
            if r.status_code != 200 or not r.content or len(r.content) > MAX_BYTES:
                return pid, url, False
            with open(os.path.join(folder, pid + ".img"), "wb") as f:
                f.write(r.content)
            return pid, url, True
        except requests.RequestException:
            return pid, url, False

    n = 0
    with ThreadPoolExecutor(8) as pool:
        for pid, url, ok in pool.map(one, todo):
            n += 1
            if ok:
                got[pid] = url
            else:
                failed += 1
            if n % 1000 == 0:
                print(f"  {n}/{len(todo)} (failed {failed})", flush=True)
    book = {}
    if os.path.exists(SOURCES_FILE):
        with open(SOURCES_FILE) as f:
            book = json.load(f)
    for pid, url in got.items():
        entries = [e for e in book.get(pid, []) if e["source"] != args.source]
        entries.append({"source": args.source, "url": url, "file": f"{args.source}/{pid}.img"})
        book[pid] = entries
    with open(SOURCES_FILE, "w") as f:
        json.dump(book, f)
    print(f"done: {len(got)} downloaded, {failed} failed", flush=True)


if __name__ == "__main__":
    main()
