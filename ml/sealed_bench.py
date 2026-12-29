#!/usr/bin/env python3
"""How often does a fake phone shot of a box bring up the right product? (ML venv)
   python ml/sealed_bench.py [--n 300] [--levels 1,2,3] [--index PATH]
Prints, per level: right product first (top 1) and in the top 5. Seeded, so reruns match."""
import argparse
import os
import json
import sys
import random
import subprocess
import tempfile
import zlib

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))   # sealed_text.py lives in the repo root
import embedder
import identify
import sealed
import sealed_shots
import sealed_text


WEIGHTS = (0.0, 0.1, 0.15, 0.25)


def read_text(img):
    """tesseract on the whole shot (sparse text mode); '' if it fails."""
    with tempfile.NamedTemporaryFile(suffix=".jpg") as f:
        img.save(f.name, quality=90)
        try:
            return subprocess.run(["tesseract", f.name, "stdout", "--psm", "11"], capture_output=True, text=True, timeout=60).stdout
        except Exception:
            return ""


def route(photos_dirs, idx):
    """Real CARD photos: does it stay a card answer (box similarity not above card similarity + the margin)?"""
    from index import Index
    from PIL import ImageOps
    import glob
    cards = Index()
    ok = n = 0
    for d in photos_dirs:
        for f in sorted([f for e in ("jpg", "jpeg", "png", "webp") for f in glob.glob(os.path.join(os.path.expanduser(d), "*." + e))]):
            p = ImageOps.exif_transpose(Image.open(f)).convert("RGB")
            p.thumbnail((1400, 1400))
            q = embedder.embed(identify.crops_of(p))
            n += 1
            ok += not float(idx.scores(q).max()) > float(cards.scores(q).max()) + identify.SEALED_MARGIN
    print(f"real card photos routed to the card index: {ok}/{n}")


def run(n=300, levels=(1, 2, 3), index=None, seed=7, folder=sealed.FOLDER, names_file=None, boxroute=False):
    cards = __import__("index").Index() if boxroute else None
    names = {k: v[0] for k, v in json.load(open(names_file)).items()} if names_file else None
    idx = sealed.SealedIndex(index) if index else sealed.SealedIndex()
    rnd = random.Random(seed)
    pool = [k for k in idx.keys if os.path.exists(os.path.join(folder, k + ".img"))]
    pick = rnd.sample(pool, min(n, len(pool)))
    result = {}
    for level in levels:
        t1 = t5 = routed = 0
        txt = {w: [0, 0] for w in WEIGHTS}
        for j, k in enumerate(pick):
            pic = Image.open(os.path.join(folder, k + ".img")); pic.load()
            shot = sealed_shots.make_box_shot(pic, seed=zlib.crc32(f"{k}-{level}-{seed}".encode()) % 100000, level=level)
            q = embedder.embed(identify.box_crops_of(shot))
            cands = idx.top(q, 10)
            if cards is not None:
                routed += idx.top(q[:4], 1)[0][1] > float(cards.scores(q[:4]).max()) + identify.SEALED_MARGIN
            top = [c for c, _ in cands[:5]]
            if names:
                text = read_text(shot)
                for w in WEIGHTS:
                    r = [c for c, _ in sealed_text.rerank(cands, text, names, w)]
                    txt[w][0] += r[0] == k
                    txt[w][1] += k in r[:5]
            t1 += top[0] == k
            t5 += k in top
        result[level] = (t1 / len(pick), t5 / len(pick))
        if cards is not None:
            print(f"   box shots routed to the box index (not cards): {routed / len(pick):.0%}", flush=True)
        if names:
            for w, (a, b) in txt.items():
                print(f"   + box text, weight {w}: first {a / len(pick):.0%}, top 5 {b / len(pick):.0%}", flush=True)
        print(f"level {level}: right product first {t1}/{len(pick)} = {t1 / len(pick):.0%}, in top 5 {t5}/{len(pick)} = {t5 / len(pick):.0%}", flush=True)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--levels", default="1,2,3")
    ap.add_argument("--index")
    ap.add_argument("--boxroute", action="store_true", help="also check fake box shots score higher against boxes than against cards")
    ap.add_argument("--route", nargs="*", help="folders of real card photos to check they still go to cards")
    ap.add_argument("--names", help="JSON {tcgplayer_id: [name, family]}: turns on the box-text test")
    a = ap.parse_args()
    if a.route:
        route(a.route, sealed.SealedIndex(a.index) if a.index else sealed.SealedIndex())
    run(a.n, [int(x) for x in a.levels.split(",")], a.index, names_file=a.names, boxroute=a.boxroute)
