#!/usr/bin/env python3
"""Download a few hundred larger card pictures (TCGplayer CDN, 1000 px box) for the grade-check bench only.

Takes a TSV of "poketrace_id<TAB>tcgplayer_id" lines (made from our own table). Files go to ~/buynder-ml/cache/hires/,
outside the repo. Polite: a User-Agent that says what this is, 2 requests a second, no retries, resume-safe.
  python ml/fetch_hires.py ids.tsv
"""
import os
import sys
import time

import requests

FOLDER = os.path.expanduser("~/buynder-ml/cache/hires")
UA = "BuynderReferenceFetcher/1.0 (personal card-price project; polite, 2 requests/second)"


def main(path):
    os.makedirs(FOLDER, exist_ok=True)
    s = requests.Session()
    s.headers["User-Agent"] = UA
    ok = bad = 0
    for line in open(path, encoding="utf-8").read().split("\n"):
        if "\t" not in line:
            continue
        pid, tid = line.split("\t")
        dest = os.path.join(FOLDER, pid + ".img")
        if os.path.exists(dest):
            continue
        try:
            r = s.get(f"https://tcgplayer-cdn.tcgplayer.com/product/{tid}_in_1000x1000.jpg", timeout=20)
            if r.status_code == 200 and len(r.content) < 3_000_000:
                open(dest, "wb").write(r.content)
                ok += 1
            else:
                bad += 1
        except requests.RequestException:
            bad += 1
        time.sleep(0.5)
    print(f"saved {ok}, failed {bad}")


if __name__ == "__main__":
    main(sys.argv[1])
