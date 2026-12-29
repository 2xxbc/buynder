#!/usr/bin/env python3
"""Flash on a card: does the grade stay honest? (ML venv; flat synthetic cards, no photo gate.)
For clean and worn cards (front + back) a blown-out flash spot is put on the middle, on an edge and on a corner of the FRONT and the
BACK. Each case is measured two ways: `masked` = what the site does now (the spot, with a margin, is left out and marked "not checked")
and `naive` = what it would do if it counted the spot as part of the card. Both go through grade_combine.combine.
The check that matters: a worn card must never get a BETTER grade with flash than without.
Run:  python flash_bench.py [--n 10]"""
import argparse
import os
import sys

import numpy as np
from PIL import Image

import grade_bench as gb
import grade_shots as gs
import grading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import grade_combine  # noqa: E402

SPOTS = {"none": None, "middle": (grading.W // 2, grading.H // 2), "edge (top)": (grading.W // 2, 6), "corner (top left)": (24, 24)}


def flash(card, where, sigma=48):
    """A blown-out spot: white with a soft halo centred on `where` (x, y)."""
    if where is None:
        return card
    a = np.asarray(card.convert("RGB"), dtype=np.float32)
    yy, xx = np.mgrid[:grading.H, :grading.W]
    d2 = (xx - where[0]) ** 2 + (yy - where[1]) ** 2
    alpha = np.clip(1.7 * np.exp(-d2 / (2 * sigma ** 2)), 0, 1)[..., None]
    return Image.fromarray((a * (1 - alpha) + 255 * alpha).clip(0, 255).astype(np.uint8))


def measured(card, side, masked):
    flat = gb.flat(card)
    table = grading.table_colour(Image.new("RGB", (grading.W + 80, grading.H + 80), (40, 36, 34)))
    return grading.measure(flat, side, table, grading.glare_mask(flat) if masked else None)


def run(front, back, where_front, where_back, masked):
    f = measured(flash(front, where_front), "front", masked)
    b = measured(flash(back, where_back), "back", masked)
    return grade_combine.combine(f, b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=10)
    n = ap.parse_args().n
    cards = gs.reference_cards(n, seed=3)
    back0 = gs.rounded(gs.make_back())
    worn = [(gs.rounded(gs.chip_corners(gs.whiten_edges(c, 1.0, i), 1.0, i)), gs.rounded(gs.scratch(gs.chip_corners(gs.whiten_edges(back0, 1.0, i), 1.0, i), 2, i))) for i, c in enumerate(cards)]
    clean = [(c, back0) for c in cards]
    print(f"{'cards':6}{'flash on':20}{'mode':8}{'mean grade':>11}{'vs no flash':>12}{'better than no flash':>22}{'range width':>13}{'confidence':>12}")
    for label, pairs in (("clean", clean), ("worn", worn)):
        base = [run(f, b, None, None, True)["grade"] for f, b in pairs]
        for sname, where in SPOTS.items():
            for masked in (True, False):
                if sname == "none" and not masked:
                    continue
                res = [run(f, b, where, where, masked) for f, b in pairs]
                g = [r["grade"] for r in res]
                better = sum(1 for x, y in zip(g, base) if x > y)
                width = np.mean([r["range"][1] - r["range"][0] for r in res])
                conf = {c: sum(1 for r in res if r["confidence"] == c) for c in ("high", "medium", "low")}
                print(f"{label:6}{sname:20}{'masked' if masked else 'naive':8}{np.mean(g):>11.1f}{np.mean(g) - np.mean(base):>+12.1f}{better:>16} of {n:<3}{width:>13.1f}   {conf}")


if __name__ == "__main__":
    main()
