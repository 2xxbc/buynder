#!/usr/bin/env python3
"""Measure top-1 / top-5 accuracy on fake phone shots made from reference pictures.
  ~/buynder-ml/venv/bin/python ml/evaluate.py --n 200 --level 2 [--crops prior|full|both]
Queries are made from the TCGplayer picture when a card has one (a different picture from the indexed PokeTrace
one, so it isn't just matching a picture to itself), otherwise from the PokeTrace picture."""
import argparse
import os
import random
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import augment  # noqa: E402
import embedder  # noqa: E402
from index import Index  # noqa: E402

CACHE = os.path.join(embedder.ML_DIR, "cache")
PRIOR = [(0.07, 0.09, 0.90, 0.88), (0.12, 0.12, 0.88, 0.86), (0.04, 0.05, 0.96, 0.96), (0.20, 0.20, 0.80, 0.80)]


def crops_of(photo, mode):
    w, h = photo.size
    boxes = [(0, 0, w, h)] if mode == "full" else [(int(a * w), int(b * h), int(c * w), int(d * h)) for a, b, c, d in PRIOR]
    if mode == "both":
        boxes.append((0, 0, w, h))
    return [photo.crop(b) for b in boxes]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--level", type=int, default=2)
    ap.add_argument("--crops", default="prior", choices=["prior", "full", "both"])
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--same-source", action="store_true", help="query from the indexed picture itself (easier)")
    args = ap.parse_args()
    idx = Index(sources=("poketrace",))
    rnd = random.Random(args.seed)
    cards = list(idx.card_ids)
    rnd.shuffle(cards)
    hits1 = hits5 = 0
    t0 = time.time()
    done = 0
    for cid in cards:
        tp = os.path.join(CACHE, "tcgplayer", cid + ".img")
        base = os.path.join(CACHE, "poketrace", cid + ".img") if args.same_source or not os.path.exists(tp) else tp
        try:
            card = Image.open(base).convert("RGB")
        except Exception:
            continue
        shot = augment.make_shot(card, rnd.randint(0, 10**9), args.level)
        q = embedder.embed(crops_of(shot, args.crops))
        top = [c for c, _ in idx.top(q, 5)]
        hits1 += top[0] == cid
        hits5 += cid in top
        done += 1
        if done >= args.n:
            break
    print(f"cards in index {len(idx.card_ids)} | level {args.level} crops {args.crops} | n={done} | "
          f"top-1 {hits1 / done:.1%}  top-5 {hits5 / done:.1%} | {(time.time() - t0) / done:.2f}s per shot")


if __name__ == "__main__":
    main()
