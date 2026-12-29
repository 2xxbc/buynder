#!/usr/bin/env python3
"""Does a bare, perfect card score high, and a worn one clearly lower? (ML venv.) Front + back pairs through analyze() and grade_combine.
Fronts are real reference cards. Backs use REAL back artwork when a flat picture of a real back is given (`--back card.png`, e.g. one flattened from a
photo; never committed), else grade_shots.make_back_art (logos with outlines, swirls, ball; still a drawing). Wear is made with known strength on
both sides: whitened edges, chipped corners and scratches (strength 0 = perfect, 0.3 light, 0.6 medium, 1.0 heavy). Each pair is shot twice (two
seeds: position, slight tilt, light) on a WHITE and a BLACK table.
Printed per table and strength: pairs that passed the photo check, mean grade, lowest and highest, how many are 8 or higher, and whether the two
shots of the same card agree within 1.
Run:  python wear_bench.py [--n 3] [--back /path/flat-back.png]"""
import argparse
import os
import sys
import collections

import numpy as np
from PIL import Image

import grade_shots as gs
import grading
import surface_bench as sb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import grade_combine  # noqa: E402

LEVELS = (0.0, 0.3, 0.6, 1.0)


def shot(card, name, seed, dim):
    """surface_bench.shot, but the card's rounded corners are kept (its own shot() drops the alpha, which makes a square card the grader rightly
    calls 'in a sleeve')."""
    from PIL import ImageFilter
    rnd = np.random.RandomState(seed + 7)
    W, H = 1200, 1600
    bg = sb.surface(name, (W, H), seed, dim)
    cw = int(W * rnd.uniform(0.5, 0.7))
    ch = int(cw * 88 / 63)
    x0, y0 = (W - cw) // 2 + rnd.randint(-40, 40), (H - ch) // 2 + rnd.randint(-50, 50)
    ang = np.radians(rnd.uniform(-4, 4))
    corners = [(0, 0), (cw, 0), (cw, ch), (0, ch)]
    dst = []
    for cx, cy in corners:
        rx, ry = cx - cw / 2, cy - ch / 2
        dst.append((rx * np.cos(ang) - ry * np.sin(ang) + cw / 2 + rnd.uniform(-0.02, 0.02) * cw + x0,
                    rx * np.sin(ang) + ry * np.cos(ang) + ch / 2 + rnd.uniform(-0.02, 0.02) * ch + y0))
    co = grading._perspective_coeffs(corners, dst)
    rgba = card.convert("RGBA").resize((cw, ch))
    alpha = rgba.getchannel("A")
    flat = Image.fromarray(np.clip(np.asarray(rgba.convert("RGB"), np.float32) * dim, 0, 255).astype(np.uint8))
    warped = flat.transform((W, H), Image.PERSPECTIVE, co, Image.BICUBIC)
    mask = alpha.transform((W, H), Image.PERSPECTIVE, co, Image.BICUBIC).filter(ImageFilter.GaussianBlur(0.8))
    bg.paste(warped, (0, 0), mask)
    return bg.filter(ImageFilter.GaussianBlur(0.7)), dst


def worn(card, amount, seed):
    if amount == 0:
        return gs.rounded(card, 30)                      # a real card always has rounded corners (without them the sleeve check refuses the shot)
    im = gs.scratch(gs.chip_corners(gs.whiten_edges(card, amount, seed), amount, seed), amount, seed)
    return gs.rounded(im, 30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--back", default=None)
    args = ap.parse_args()
    fronts = gs.reference_cards(args.n, seed=44)
    if args.back and os.path.exists(args.back):
        back0 = gs.rounded(Image.open(args.back).convert("RGB").resize((gs.W, gs.H)), 30)
        kind = "real back picture"
    else:
        back0 = gs.rounded(gs.make_back_art(), 30)
        kind = "drawn back (logos, swirls, ball)"
    print(f"backs: {kind}")
    print(f"{'table':6}{'wear':>6}{'passed':>9}{'mean':>6}{'min':>5}{'max':>5}{'>=8':>5}{'agree<=1':>10}   refused for")
    for table in ("white", "black"):
        for amount in LEVELS:
            grades, agree, tot_agree, why = [], 0, 0, collections.Counter()
            for i, f in enumerate(fronts):
                fw, bw = worn(f, amount, i), worn(back0, amount, i + 50)
                pair = []
                for rep in range(2):
                    seed = i * 10 + rep * 3 + 1
                    rf = grading.analyze(shot(fw, table, seed, 1.0)[0], "front")
                    rb = grading.analyze(shot(bw, table, seed + 1, 1.0)[0], "back")
                    if rf.get("ok") and rb.get("ok"):
                        pair.append(grade_combine.combine(rf, rb)["grade"])
                    else:
                        why.update(p["code"] for r in (rf, rb) if not r.get("ok") for p in r["problems"])
                grades += pair
                if len(pair) == 2:
                    tot_agree += 1
                    agree += abs(pair[0] - pair[1]) <= 1
            if grades:
                print(f"{table:6}{amount:>6}{len(grades):>9}{np.mean(grades):>6.1f}{min(grades):>5}{max(grades):>5}{sum(g >= 8 for g in grades):>5}{agree:>6}/{tot_agree:<3}   {dict(why)}", flush=True)
            else:
                print(f"{table:6}{amount:>6}{0:>9}{'-':>6}{'-':>5}{'-':>5}{'-':>5}{'-':>10}   {dict(why)}", flush=True)


if __name__ == "__main__":
    main()
