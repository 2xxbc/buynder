#!/usr/bin/env python3
"""How far can a tilted photo be flattened before the numbers stop being trustworthy? (ML venv; synthetic cards, known geometry.)
A reference card (clean with an off-centre print, and a worn copy) is rendered as a real camera sees a card tilted by 0..35 degrees about
the horizontal axis (top away), the vertical axis (left away) and the diagonal, from phone-like distance (focal 1000 px, card about 660 px wide
when flat), on a plain light-grey table. The far side is blurred (depth of field) and the whole shot gets a little blur and noise.
Each shot goes through grading.analyze(level=True). Compared with the SAME card shot flat (0 degrees):
  right      = trusted outline within 25 px of the true corners (of 1200 x 1600)
  centering  = change of the left/right and top/bottom share, in points (None counts as 'not measured', reported separately)
  wear       = change of the mean edge-whitening share, mean corner share and the surface-line share
Run:  python tilt_bench.py [--n 3] [--angles 0,5,10,...] [--table grey|black|white]"""
import argparse
import collections

import numpy as np
from PIL import Image, ImageFilter

import grade_shots as gs
import grading

F = 1000.0                           # focal length in photo px
PW, PH = 1200, 1600
DZ = F * grading.W / 660.0           # camera distance so a flat card is about 660 px wide
TABLES = {"grey": (190, 190, 194), "black": (22, 22, 24), "white": (238, 238, 236)}


def rotation(theta_deg, axis_deg):
    t, a = np.radians(theta_deg), np.radians(axis_deg)
    ux, uy = np.cos(a), np.sin(a)
    c, s = np.cos(t), np.sin(t)
    # rotation about the in-plane axis (ux, uy, 0)
    return np.array([[c + ux * ux * (1 - c), ux * uy * (1 - c), uy * s],
                     [ux * uy * (1 - c), c + uy * uy * (1 - c), -ux * s],
                     [-uy * s, ux * s, c]])


def project(pts, R):
    out = []
    for u, v in pts:
        X = R @ np.array([u - grading.W / 2, v - grading.H / 2, 0.0])
        z = X[2] + DZ
        out.append((F * X[0] / z + PW / 2, F * X[1] / z + PH / 2))
    return out


def depth_blur(card, R):
    """Blur the card more the further its pixels are (in depth) from the centre: the focus is on the middle."""
    a = np.asarray(card.convert("RGB"), np.float32)
    yy, xx = np.mgrid[:grading.H, :grading.W]
    z = R[2, 0] * (xx - grading.W / 2) + R[2, 1] * (yy - grading.H / 2)
    w = np.clip(np.abs(z) / 150.0, 0, 1)[..., None]
    soft = np.asarray(card.convert("RGB").filter(ImageFilter.GaussianBlur(2.2)), np.float32)
    return Image.fromarray((a * (1 - w) + soft * w).clip(0, 255).astype(np.uint8))


def render(card, theta, axis, table, seed):
    R = rotation(theta, axis)
    rgb = depth_blur(card, R) if theta else card.convert("RGB")
    alpha = card.split()[3] if card.mode == "RGBA" else Image.new("L", card.size, 255)
    corners = [(0, 0), (grading.W, 0), (grading.W, grading.H), (0, grading.H)]
    dst = project(corners, R)
    dst = [(x, y) for x, y in dst]
    co = grading._perspective_coeffs(corners, dst)
    rnd = np.random.RandomState(seed)
    bg = np.zeros((PH, PW, 3), np.float32) + np.array(TABLES[table], np.float32)
    yy, xx = np.mgrid[:PH, :PW]
    bg = bg * (1.0 - 0.18 * (((xx - PW * 0.5) / PW) ** 2 + ((yy - PH * 0.45) / PH) ** 2) * 2)[..., None]
    photo = Image.fromarray(bg.clip(0, 255).astype(np.uint8))
    warped = rgb.transform((PW, PH), Image.PERSPECTIVE, co, Image.BICUBIC)
    mask = alpha.transform((PW, PH), Image.PERSPECTIVE, co, Image.BICUBIC).filter(ImageFilter.GaussianBlur(0.8))
    photo.paste(warped, (0, 0), mask)
    a = np.asarray(photo.filter(ImageFilter.GaussianBlur(0.7)), np.float32) + rnd.normal(0, 2.0, (PH, PW, 3))
    return Image.fromarray(a.clip(0, 255).astype(np.uint8)), dst


def variants(card, i):
    off = gs.shift_print(card, dx=14, dy=-10)                    # known off-centre
    worn = gs.scratch(gs.chip_corners(gs.whiten_edges(off, 0.6, i), 0.5, i), 0.5, i)
    return {"clean": off, "worn": gs.rounded(worn, 30)}


def stats(res):
    c = res.get("centering") or {}
    e = np.mean([v["share"] or 0 for v in res["edges"].values()]) if "edges" in res else None
    k = np.mean([v["share"] or 0 for v in res["corners"].values()]) if "corners" in res else None
    s = (res.get("surface") or {}).get("share") if "surface" in res else None
    return {"lr": (c.get("lr") or (None,))[0], "tb": (c.get("tb") or (None,))[0], "edge": e, "corner": k, "surf": s}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=3)
    ap.add_argument("--angles", default="0,5,10,15,20,25,30,35")
    ap.add_argument("--table", default="grey")
    ap.add_argument("--axes", default="0,90,45")
    args = ap.parse_args()
    angles = [int(a) for a in args.angles.split(",")]
    cards = gs.reference_cards(args.n, seed=33)
    print(f"{'axis':>5}{'tilt':>5}{'skew':>6}{'graded':>8}{'right':>7}{'lr err':>8}{'tb err':>8}{'unmeas':>8}{'WRONG':>6}{'edge d':>8}{'corner d':>9}{'surf d':>8}   refused for")
    for axis in [int(a) for a in args.axes.split(",")]:
        flat = {}
        for i, c in enumerate(cards):
            for name, v in variants(c, i).items():
                photo, _ = render(v, 0, axis, args.table, i)
                flat[(i, name)] = stats(grading.analyze(photo, "front", level=True))
        for th in angles:
            n = right = graded = unm = wrong = 0
            lr, tb, ed, co, su, skews = [], [], [], [], [], []
            why = collections.Counter()
            for i, c in enumerate(cards):
                for name, v in variants(c, i).items():
                    photo, truth = render(v, th, axis, args.table, i)
                    res = grading.analyze(photo, "front", level=True)
                    n += 1
                    q = None
                    f = grading.find_card(photo, True)
                    if f and grading.card_edges_found(photo, f[0]):
                        q = f[0]
                        right += max(min(np.hypot(px - tx, py - ty) for tx, ty in truth) for px, py in q) < 25
                    if not res.get("ok"):
                        why.update(p["code"] for p in res["problems"])
                        continue
                    graded += 1
                    skews.append(res["skew"])
                    s, b = stats(res), flat[(i, name)]
                    if q is not None and max(min(np.hypot(px - tx, py - ty) for tx, ty in truth) for px, py in q) >= 25:
                        wrong += 1
                    for key, bucket in (("lr", lr), ("tb", tb)):
                        if s[key] is None or b[key] is None:
                            unm += 1
                        else:
                            bucket.append(abs(s[key] - b[key]))
                    ed.append((s["edge"] or 0) - (b["edge"] or 0)); co.append((s["corner"] or 0) - (b["corner"] or 0)); su.append((s["surf"] or 0) - (b["surf"] or 0))
            f = lambda xs: f"{np.mean(xs):.1f}" if xs else "-"
            g = lambda xs: f"{np.mean(xs):+.3f}" if xs else "-"
            print(f"{axis:>5}{th:>5}{(np.mean(skews) if skews else float('nan')):>6.2f}{graded:>5}/{n:<2}{right:>5}/{n:<1}{f(lr):>8}{f(tb):>8}{unm:>8}{wrong:>6}{g(ed):>8}{g(co):>9}{g(su):>8}   {dict(why)}")


if __name__ == "__main__":
    main()
