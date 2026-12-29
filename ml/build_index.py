#!/usr/bin/env python3
"""Embed every cached reference picture once (an overnight job is fine). Resume-safe: chunk files in
~/buynder-ml/index/chunk_NNNNN.npz hold (keys 'source/card_id', vectors). Run in the ML venv:
  ~/buynder-ml/venv/bin/python ml/build_index.py [--max N]
"""
import argparse
import glob
import os
import sys
import time

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import embedder  # noqa: E402

INDEX = os.path.join(embedder.ML_DIR, "index")
CACHE = os.path.join(embedder.ML_DIR, "cache")
CHUNK = 1000


def done_keys():
    keys = set()
    for f in glob.glob(os.path.join(INDEX, "chunk_*.npz")):
        keys.update(np.load(f, allow_pickle=False)["keys"].tolist())
    return keys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=0)
    args = ap.parse_args()
    os.makedirs(INDEX, exist_ok=True)
    have = done_keys()
    todo = []
    for src in ("poketrace", "tcgplayer", "tcgdex"):
        for f in sorted(glob.glob(os.path.join(CACHE, src, "*.img"))):
            key = f"{src}/{os.path.basename(f)[:-4]}"
            if key not in have:
                todo.append((key, f))
    if args.max:
        todo = todo[:args.max]
    print(f"{len(have)} embedded, {len(todo)} to do", flush=True)
    n_chunk = len(glob.glob(os.path.join(INDEX, "chunk_*.npz")))
    t0 = time.time()
    for i in range(0, len(todo), CHUNK):
        part, images, keys = todo[i:i + CHUNK], [], []
        for key, f in part:
            try:
                im = Image.open(f)
                im.load()
                images.append(im.convert("RGB"))
                keys.append(key)
            except Exception:
                pass                                             # a broken download: skipped, never embedded
        vecs = embedder.embed(images)
        n_chunk += 1
        np.savez(os.path.join(INDEX, f"chunk_{n_chunk:05d}.npz"), keys=np.array(keys), vecs=vecs)
        print(f"  {i + len(part)}/{len(todo)}  {(time.time() - t0) / (i + len(part)):.3f}s each", flush=True)
    print("done", flush=True)


if __name__ == "__main__":
    main()
