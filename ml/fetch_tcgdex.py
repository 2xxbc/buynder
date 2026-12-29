#!/usr/bin/env python3
"""Download TCGdex reference pictures (api.tcgdex.net, free open API) for cards we already track.

TCGdex has its own card ids, so each TCGdex card is matched to our cards by SET NAME + CARD NUMBER (and a loose name
check). One picture can serve several of our rows (holo / reverse variants share a number). Files go to
~/buynder-ml/cache/tcgdex/<our poketrace_id>.img, the folder build_index.py already reads, and sources.json records
where each came from. English only: our price database has no Japanese cards, so a Japanese picture has nothing to
point at (see docs/learning for the numbers).

Polite: a User-Agent that says what this is, at most 4 requests a second in total, no retries, resume-safe (a
card whose file exists is skipped), small (low-resolution) pictures. Run with the app's venv (it reads our table):
  venv/bin/python ml/fetch_tcgdex.py [--limit N] [--rate 4] [--dry-run]
Then embed with the ML venv:  ~/buynder-ml/venv/bin/python ml/build_index.py
"""
import argparse
import json
import os
import re
import sys
import threading
import time

import requests

ML_DIR = os.environ.get("BUYNDER_ML_DIR") or os.path.expanduser("~/buynder-ml")
FOLDER = os.path.join(ML_DIR, "cache", "tcgdex")
SOURCES_FILE = os.path.join(ML_DIR, "sources.json")
API = "https://api.tcgdex.net/v2/en"
UA = "BuynderReferenceFetcher/1.0 (personal card-price project; polite, 4 requests/second)"
MAX_BYTES = 3_000_000


def norm(text):
    text = (text or "").lower().replace("&", "and").replace("é", "e")
    return re.sub(r"[^a-z0-9]+", "", text)


def number_key(text):
    """'173/167' -> '173', '001' -> '1', 'TG01/TG30' -> 'TG1': the part before the slash without leading zeros."""
    head = (text or "").split("/")[0].strip().upper()
    m = re.match(r"^([A-Z]*)0*(\d+)$", head)
    return (m.group(1) + m.group(2)) if m else head


def names_agree(a, b):
    a, b = norm(a), norm(b)
    return bool(a and b and (a == b or a in b or b in a))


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


def our_cards():
    sys.path.insert(0, os.environ.get("BUYNDER_APP_DIR") or os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    import app  # same .env as the site; values never printed
    conn = app.mysql.connector.connect(**app.db_config)
    cur = conn.cursor()
    cur.execute("SELECT poketrace_id, name, set_name, card_number FROM market_cards WHERE card_number IS NOT NULL")
    rows = cur.fetchall()
    conn.close()
    by_set = {}
    for pid, name, set_name, number in rows:
        by_set.setdefault(norm(set_name), {}).setdefault(number_key(number), []).append((pid, name))
    return by_set


def find_set(by_set, tcgdex_name):
    """Our set table for a TCGdex set name: same name, or with/without a series prefix such as 'EX ' or 'XY: '."""
    key = norm(tcgdex_name)
    if key in by_set:
        return by_set[key]
    if len(key) >= 6:
        close = [k for k in by_set if k.endswith(key) or key.endswith(k) and len(k) >= 6]
        if len(close) == 1:                      # only when it is unambiguous
            return by_set[close[0]]
    return None


def plan(by_set, get):
    """[(url, [our ids])] for every TCGdex card that matches one of ours."""
    jobs, unmatched_sets = [], []
    for s in get(f"{API}/sets") or []:
        ours = find_set(by_set, s["name"])
        if not ours:
            unmatched_sets.append(s["name"])
            continue
        detail = get(f"{API}/sets/{s['id']}") or {}
        for c in detail.get("cards", []):
            if not c.get("image"):
                continue
            hits = [pid for pid, name in ours.get(number_key(c.get("localId")), []) if names_agree(name, c.get("name"))]
            if hits:
                jobs.append((c["image"] + "/low.webp", hits))
    return jobs, unmatched_sets


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--rate", type=float, default=4.0)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    os.makedirs(FOLDER, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = UA
    lim = Limiter(args.rate)

    def get(url):
        lim.wait()
        r = session.get(url, timeout=20)
        return r.json() if r.status_code == 200 else None

    jobs, unmatched = plan(our_cards(), get)
    todo = [(u, [p for p in ids if not os.path.exists(os.path.join(FOLDER, p + ".img"))]) for u, ids in jobs]
    todo = [(u, ids) for u, ids in todo if ids]
    if args.limit:
        todo = todo[:args.limit]
    print(f"{len(jobs)} TCGdex cards matched ours ({sum(len(i) for _, i in jobs)} of our rows); "
          f"{len(todo)} pictures to download; {len(unmatched)} TCGdex sets had no match in our tables", flush=True)
    if args.dry_run:
        return
    got, failed = {}, 0
    for n, (url, ids) in enumerate(todo, 1):
        lim.wait()
        try:
            r = session.get(url, timeout=20)
            if r.status_code != 200 or not r.content or len(r.content) > MAX_BYTES:
                failed += 1
                continue
        except requests.RequestException:
            failed += 1
            continue
        for pid in ids:
            with open(os.path.join(FOLDER, pid + ".img"), "wb") as f:
                f.write(r.content)
            got[pid] = url
        if n % 1000 == 0:
            print(f"  {n}/{len(todo)} (failed {failed})", flush=True)
    book = {}
    if os.path.exists(SOURCES_FILE):
        with open(SOURCES_FILE) as f:
            book = json.load(f)
    for pid, url in got.items():
        entries = [e for e in book.get(pid, []) if e["source"] != "tcgdex"]
        entries.append({"source": "tcgdex", "url": url, "file": f"tcgdex/{pid}.img"})
        book[pid] = entries
    with open(SOURCES_FILE, "w") as f:
        json.dump(book, f)
    print(f"done: {len(got)} cards saved, {failed} failed", flush=True)


if __name__ == "__main__":
    main()
