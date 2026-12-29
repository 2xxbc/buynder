#!/usr/bin/env python3
"""Bench for the grade check (ML venv): `python grade_bench.py [--n 40] [--part gate|centering|wear|side|all]`.
Everything here is synthetic: clean reference pictures + fake wear of known size + fake phone shots. See docs/learning/grading.md."""
import argparse
import collections
import sys

import numpy as np

import grade_shots as gs
import grading


def flat(card):
    """A card on a table as grading.straighten(..., MARGIN) would give it, then cut at the card's real edge."""
    from PIL import Image
    m = grading.MARGIN
    big = Image.new("RGB", (grading.W + 2 * m, grading.H + 2 * m), (40, 36, 34))
    big.paste(card.convert("RGB"), (m, m), card.split()[3] if card.mode == "RGBA" else None)
    return grading.refine(big)


def part_centering(cards):
    nf, errs, big = 0, [], 0
    for c in cards:
        m0 = grading.centering(flat(c))
        if m0["lr"] is None or m0["tb"] is None:
            nf += 1
            continue
        for dx in (4, 8):
            m = grading.centering(flat(gs.shift_print(c, dx=dx)))
            if m["lr"] is None:
                continue
            w = m0["widths"]
            L, R = w["left"] + dx, w["right"] - dx
            errs.append(m["lr"][0] - round(100 * L / (L + R)))
    e = np.abs(errs)
    print(f"centering (flat cards): no printed border found on {nf} of {len(cards)} (reported as 'cannot measure')")
    print(f"  left/right share error in points: median {np.median(e):.1f}, 90th percentile {np.percentile(e, 90):.1f}, within 3 points {100 * np.mean(e <= 3):.0f}% (n={len(e)})")


def part_wear(cards):
    rows = collections.defaultdict(list)
    for c in cards:
        for amt in (0, 0.5, 1.0):
            card = gs.on_table(gs.whiten_edges(c, amt, 5)) if amt else gs.on_table(c)
            wd = grading.centering(card)["widths"]
            e = grading.edge_wear(card, wd)
            rows[("edges", amt)].append(np.mean([v["share"] for v in e.values()]))
            card = gs.on_table(gs.chip_corners(c, amt, 5)) if amt else gs.on_table(c)
            rows[("corners", amt)].append(max(v["share"] for v in grading.corner_wear(card, grading.centering(card)['widths']).values()))
    for k, v in sorted(rows.items()):
        print(f"{k[0]:8s} wear amount {k[1]}: mean share {np.mean(v):.3f}, 90th percentile {np.percentile(v, 90):.3f}")
    back = gs.on_table(gs.rounded(gs.make_back()))
    for amt in (0, 0.5, 1, 2):
        vals = [grading.surface(gs.scratch(back, amt, s) if amt else back, "back")["share"] for s in range(8)]
        print(f"back scratches amount {amt}: share {np.mean([v for v in vals if v is not None]):.5f}")


def part_rounding(cards):
    """Corner radius read back from flat cards whose corners were cut to a known radius (px on the 630 px wide picture)."""
    print("corner rounding (flat cards; a fresh card is built with radius 30):")
    for r in (30, 38, 46, 56, 70):
        got = []
        for c in cards:
            card = gs.on_table(gs.round_corners(c, r))
            rr = grading.corner_rounding(card, np.array([40.0, 36.0, 34.0]), grading.centering(card)["widths"])
            got += [v["radius"] for v in rr.values() if v["radius"] is not None]
        got = np.array(got)
        print(f"  true radius {r:2d}: read median {np.median(got):.1f}, 10th-90th percentile {np.percentile(got, 10):.1f}-{np.percentile(got, 90):.1f}, corners read {len(got)}")


def part_roundshots(cards):
    """The same, but through the whole pipeline: fake phone shot (plain table, tilt, blur, glare, JPEG) -> gate -> measure."""
    print("corner rounding on fake phone shots (plain table):")
    for r in (30, 46, 60):
        got, med, refused = [], [], 0
        for i, c in enumerate(cards):
            res = grading.analyze(gs.plain_shot(gs.round_corners(c, r), i * 3 + 1, 1), "front")
            if not res.get("corners"):
                refused += 1
                continue
            rad = [v["radius"] for v in res["corners"].values() if v.get("radius") is not None]
            got += rad
            if len(rad) >= 3:
                med.append(float(np.median(rad)))
        got, med = np.array(got), np.array(med)
        print(f"  per photo, the median of its corners: {np.median(med):.1f} (10th-90th percentile {np.percentile(med, 10):.1f}-{np.percentile(med, 90):.1f})")
        print(f"  true radius {r:2d}: read median {np.median(got):.1f}, 10th-90th percentile {np.percentile(got, 10):.1f}-{np.percentile(got, 90):.1f}, photos refused {refused}/{len(cards)}, corners read {len(got)}")


def part_side(cards):
    print("fronts called back:", sum(grading.side_of(gs.on_table(c))[0] == "back" for c in cards), "of", len(cards))
    back = gs.rounded(gs.make_back())
    ok = sum(grading.analyze(gs.plain_shot(back, i, 1), "back").get("side") == "back" for i in range(30))
    print(f"fake backs in fake shots called back: {ok}/30 (the back is a drawing, not a real one)")


def _glared(photo, seed):
    import random
    import augment
    img = photo
    for k in range(3):
        img = augment.glare(img, random.Random(seed * 3 + k), 0.95)
    return img


def part_gate(cards):
    for lvl in (1, 2, 3):
        cnt = collections.Counter()
        for i, c in enumerate(cards):
            r = grading.analyze(gs.plain_shot(c, i * 7 + lvl, lvl), "front")
            cnt["pass" if r["ok"] else "refused"] += 1
            for p in r["problems"]:
                cnt[p["code"]] += 1
        print(f"gate, fake shots level {lvl}: {dict(cnt)}")
    # one fault at a time: the gate must name it
    import io
    from PIL import ImageFilter
    sub = cards[:20]
    hit = {"blurry": 0, "glare": 0, "tilted": 0, "too_small": 0, "corners_cut": 0, "wrong_side": 0}
    back = gs.rounded(gs.make_back())
    for i, c in enumerate(sub):
        base = gs.plain_shot(c, i, 1)
        hit["blurry"] += any(p["code"] == "blurry" for p in grading.analyze(base.filter(ImageFilter.GaussianBlur(6)), "front")["problems"])
        small = base.resize((int(base.width * 0.35), int(base.height * 0.35)))
        hit["too_small"] += any(p["code"] == "too_small" for p in grading.analyze(small, "front")["problems"])
        cut = base.crop((0, 0, int(base.width * 0.75), int(base.height * 0.75)))
        hit["corners_cut"] += any(p["code"] == "corners_cut" for p in grading.analyze(cut, "front")["problems"])
        hit["wrong_side"] += any(p["code"] == "wrong_side" for p in grading.analyze(gs.plain_shot(back, i, 1), "front")["problems"])
        hit["glare"] += any(p["code"] == "glare" for p in grading.analyze(_glared(base, i), "front")["problems"])
        hit["tilted"] += any(p["code"] == "tilted" for p in grading.analyze(gs.plain_shot(c, i, 3), "front")["problems"])
    print("one fault at a time, named correctly (of 20):", hit)


def part_grades(cards):
    """Whole pipeline on fake phone shots of fake-worn cards (front + back): does the estimated grade fall as the wear grows?"""
    sys.path.insert(0, "..")
    import grade_combine
    back0 = gs.rounded(gs.make_back())
    kinds = [("pristine", lambda c, b, i: (c, b)),
             ("mild wear", lambda c, b, i: (gs.rounded(gs.whiten_edges(c, 0.5, i)), gs.rounded(gs.whiten_edges(b, 0.5, i)))),
             ("heavy wear", lambda c, b, i: (gs.rounded(gs.chip_corners(gs.whiten_edges(c, 1.0, i), 1.0, i)), gs.rounded(gs.scratch(gs.chip_corners(gs.whiten_edges(b, 1.0, i), 1.0, i), 2, i)))),
             ("off-centre front (about 65/35)", lambda c, b, i: (gs.shift_print(c, dx=6), b))]
    table = {}
    for name, make in kinds:
        grades, refused, n = [], 0, 0
        for i, c in enumerate(cards):
            f, b = make(c, back0, i)
            fr = grading.analyze(gs.plain_shot(f, i * 5 + 1, 1), "front")
            br = grading.analyze(gs.plain_shot(b, i * 5 + 2, 1), "back")
            n += 1
            if not (fr["ok"] and br["ok"]):
                refused += 1
                continue
            r = grade_combine.combine(fr, br)
            if r["ok"]:
                grades.append(r["grade"])
        table[name] = grades
        print(f"{name:34s} photos accepted {n - refused}/{n}; estimated grade mean {np.mean(grades):.1f}, median {np.median(grades):.0f}, range seen {min(grades)}-{max(grades)}" if grades else f"{name}: all refused")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=40)
    ap.add_argument("--part", default="all")
    ap.add_argument("--same-cards-low", action="store_true", help="the hi-res folder's cards, but the small pictures (before/after on identical cards)")
    ap.add_argument("--hires", action="store_true", help="1000 px reference pictures and 2400 x 3200 fake phone shots")
    a = ap.parse_args()
    if a.hires:
        import augment
        augment.PHOTO_W, augment.PHOTO_H = 2400, 3200
    cards = gs.reference_cards(a.n, seed=2, hires=a.hires, same_cards_low=a.same_cards_low)
    for name, fn in [("centering", part_centering), ("wear", part_wear), ("rounding", part_rounding), ("roundshots", part_roundshots), ("side", part_side), ("gate", part_gate), ("grades", part_grades)]:
        if a.part in ("all", name):
            fn(cards)
