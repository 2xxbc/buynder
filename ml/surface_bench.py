#!/usr/bin/env python3
"""Which plain surface works best for the grade-check photo? (ML venv; everything here is drawn or built from the cached reference cards.)
Cards (fronts: reference pictures; backs: grade_shots.make_back) are put on four plain surfaces, in a bright room and a dim one, with a
small tilt, a light fall-off and a little noise. For each surface and side we count, over `--n` photos:
  found  = the card finder returned a shape that analyze() would trust AND its corners are within 45 px of the true ones (of 1200x1600)
  edges  = the card's outer edge shows clearly on all four sides (grading.edge_contrast above the gate's minimum)
Run:  python surface_bench.py [--n 12]      Results and the advice that follows from them: docs/learning/grading.md"""
import argparse
import collections

import numpy as np
from PIL import Image, ImageFilter

import grade_shots as gs
import grading

SURFACES = {                          # name: (base colour, grain)
    "black": ((20, 20, 22), 2.0),
    "light grey": ((188, 188, 194), 2.0),
    "white": ((238, 238, 236), 2.0),
    "wood": ((150, 108, 70), 9.0),
}


def surface(name, size, seed, dim):
    rnd = np.random.RandomState(seed)
    base, grain = SURFACES[name]
    w, h = size
    yy, xx = np.mgrid[:h, :w]
    fall = 1.0 - 0.35 * (((xx - w * rnd.uniform(0.3, 0.7)) / w) ** 2 + ((yy - h * rnd.uniform(0.3, 0.6)) / h) ** 2) * 2
    a = np.zeros((h, w, 3), np.float32) + np.array(base, np.float32)
    if name == "wood":                                              # long grain lines
        rows = rnd.normal(0, 1, h)[:, None, None] * grain
        a = a + np.repeat(np.convolve(rnd.normal(0, 1, h), np.ones(9) / 9, mode="same")[:, None, None] * grain * 2.5, w, axis=1) + rows * 0.3
    a = a * fall[..., None] * dim + rnd.normal(0, grain, a.shape)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def shot(card, name, seed, dim):
    rnd = np.random.RandomState(seed + 7)
    W, H = 1200, 1600
    bg = surface(name, (W, H), seed, dim)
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
    flat = card.resize((cw, ch)).convert("RGB")
    flat = Image.fromarray(np.clip(np.asarray(flat, np.float32) * dim, 0, 255).astype(np.uint8))      # the card is in the same dim light
    warped = flat.transform((W, H), Image.PERSPECTIVE, co, Image.BICUBIC)
    mask = Image.new("L", (cw, ch), 255).transform((W, H), Image.PERSPECTIVE, co, Image.BICUBIC).filter(ImageFilter.GaussianBlur(0.8))
    bg.paste(warped, (0, 0), mask)
    return bg.filter(ImageFilter.GaussianBlur(0.7)), dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=12)
    n = ap.parse_args().n
    fronts = gs.reference_cards(n, seed=11)
    back = gs.rounded(gs.make_back())
    table = collections.defaultdict(lambda: [0, 0, 0])
    for light, dim in (("bright", 1.0), ("dim", 0.45)):
        for name in SURFACES:
            for side, cards in (("front", fronts), ("back", [back] * n)):
                for i, card in enumerate(cards):
                    im, truth = shot(card, name, i * 13 + 1, dim)
                    f = grading.find_card(im)
                    key = (light, name, side)
                    table[key][2] += 1
                    if f and grading.card_edges_found(im, f[0]):
                        err = max(min(np.hypot(px - tx, py - ty) for tx, ty in truth) for px, py in f[0])
                        table[key][0] += err < 45
                        table[key][1] += min(grading.edge_contrast(im, f[0])) >= grading.EDGE_CONTRAST_MIN
    print(f"{'light':7}{'surface':12}{'side':7}{'found right':>12}{'edges clear':>13}   (of {n})")
    for (light, name, side), (found, edges, total) in table.items():
        print(f"{light:7}{name:12}{side:7}{found:>12}{edges:>13}")
    print("\ntotal found right by surface (front + back, both lights, higher is better):")
    by = collections.Counter()
    for (light, name, side), (found, edges, total) in table.items():
        by[name] += found
    for name, v in by.most_common():
        print(f"  {name:12}{v} of {4 * n}")


if __name__ == "__main__":
    main()
