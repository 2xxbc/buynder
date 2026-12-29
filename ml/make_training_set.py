#!/usr/bin/env python3
"""Make fake phone shots and embed them, to train / test the small projection head (ml/train_head.py).
  ML_THREADS=3 ~/buynder-ml/venv/bin/python ml/make_training_set.py --n 6000 --seed 7 --out ~/buynder-ml/train/set_a.npz
Each row: card id, difficulty level, and the embeddings of the 4 crop guesses of that shot (4 x 768).
Resume-safe: appends in chunks of 200 next to the output name (set_a.part_0000.npz ...)."""
import argparse
import glob
import os
import random
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import augment  # noqa: E402
import embedder  # noqa: E402
from identify import crops_of  # noqa: E402
from index import Index  # noqa: E402

CACHE = os.path.join(embedder.ML_DIR, "cache")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=6000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", required=True)
    ap.add_argument("--holdout", type=int, default=0, help="1 = use only cards whose hash is odd (test cards), 0 = even (training cards)")
    args = ap.parse_args()
    out = os.path.expanduser(args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    stem = out[:-4]
    cards = sorted(Index(sources=("poketrace",)).card_ids)
    cards = [c for c in cards if (sum(map(ord, c)) % 2 == 1) == bool(args.holdout)]          # fixed train/test split by card
    random.Random(args.seed).shuffle(cards)
    have = sorted(glob.glob(stem + ".part_*.npz"))
    done = len(have) * 200
    ids, lv, vec = [], [], []
    rnd = random.Random(args.seed * 1000 + done)
    for cid in cards[done:args.n]:
        tp = os.path.join(CACHE, "tcgplayer", cid + ".img")
        if not os.path.exists(tp):
            continue
        try:
            card = Image.open(tp).convert("RGB")
        except Exception:
            continue
        level = rnd.choice((1, 2, 3))
        shot = augment.make_shot(card, rnd.randint(0, 10**9), level)
        ids.append(cid), lv.append(level), vec.append(embedder.embed(crops_of(shot)))
        if len(ids) == 200:
            np.savez(f"{stem}.part_{len(have):04d}.npz", ids=np.array(ids), level=np.array(lv), vec=np.stack(vec))
            have.append(1)
            ids, lv, vec = [], [], []
            print(f"{len(have) * 200}/{args.n}", flush=True)
    print("done")


if __name__ == "__main__":
    main()
