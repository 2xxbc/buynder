#!/usr/bin/env python3
"""A shadow edge across the photo (a hand over the table and the card). ML venv, synthetic.
Clean cards are photographed on a plain table (white paper, or black), with and without a soft or hard shadow edge that crosses BOTH
the table and the card at a random angle. For each photo we run grading.analyze and compare with the same photo without the shadow:
  outline right   = the trusted outline is within 45 px of the true corners (of 1200x1600)
  centering moved = the left/right or top/bottom share changed by more than 3 points (a number that vanished counts as "not measured", fine)
  wear added      = the edge-whitening or surface-line share went up (a shadow edge must never count as wear)
Run:  python shadow_bench.py [--n 8]"""
import argparse

import numpy as np
from PIL import Image

import grade_shots as gs
import grading
import surface_bench as sb


def shadowed(im, seed, hard):
    rnd = np.random.RandomState(seed)
    w, h = im.size
    ang = rnd.uniform(0, np.pi)
    nx, ny = np.cos(ang), np.sin(ang)
    cx, cy = w * rnd.uniform(0.35, 0.65), h * rnd.uniform(0.35, 0.65)                      # the shadow line passes near the middle, so it crosses the card
    yy, xx = np.mgrid[:h, :w]
    dist = (xx - cx) * nx + (yy - cy) * ny
    soft = 2.0 if hard else 90.0                                                           # px over which the shade fades in
    shade = 1.0 - 0.55 / (1.0 + np.exp(-dist / soft))
    return Image.fromarray((np.asarray(im, np.float32) * shade[..., None]).clip(0, 255).astype(np.uint8))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=8)
    n = ap.parse_args().n
    cards = gs.reference_cards(n, seed=21)
    print(f"{'table':8}{'shadow':8}{'outline right':>15}{'refused':>9}{'centering moved':>17}{'wear added':>12}   (of {n})")
    for table in ("white", "black"):
        for kind in ("soft", "hard"):
            right = refused = moved = wear = 0
            for i, c in enumerate(cards):
                im, truth = sb.shot(c, table, i * 5 + 2, 1.0)
                base = grading.analyze(im, "front")
                sh = grading.analyze(shadowed(im, i, kind == "hard"), "front")
                f = grading.find_card(shadowed(im, i, kind == "hard"))
                if f and grading.card_edges_found(shadowed(im, i, kind == "hard"), f[0]):
                    right += max(min(np.hypot(px - tx, py - ty) for tx, ty in truth) for px, py in f[0]) < 45
                refused += not sh.get("ok") and "centering" not in sh
                if "centering" in sh and "centering" in base:
                    for key in ("lr", "tb"):
                        a, b = base["centering"][key], sh["centering"][key]
                        moved += bool(a and b and abs(a[0] - b[0]) > 3)
                    for e in sh["edges"]:
                        wear += (sh["edges"][e]["share"] or 0) > (base["edges"][e]["share"] or 0) + 0.02
                    wear += (sh["surface"]["share"] or 0) > (base["surface"]["share"] or 0) + 0.001
            print(f"{table:8}{kind:8}{right:>15}{refused:>9}{moved:>17}{wear:>12}")


if __name__ == "__main__":
    main()
