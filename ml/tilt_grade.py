#!/usr/bin/env python3
"""Does tilting a worn card ever give it a BETTER estimated grade than the same card flat? (ML venv; front photo only, through grade_combine.)
Run: python tilt_grade.py [--n 4]"""
import argparse
import os
import sys

import numpy as np

import grade_shots as gs
import grading
import tilt_bench as tb

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import grade_combine  # noqa: E402


def grade_of(photo):
    r = grading.analyze(photo, "front", level=True)
    if not r.get("ok"):
        return None, None
    c = grade_combine.combine(r, None)
    return c["grade"], c["range"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=4)
    n = ap.parse_args().n
    cards = gs.reference_cards(n, seed=33)
    print(f"{'card':>5}{'kind':>7}{'axis':>5}{'tilt':>5}   flat grade   tilted grade (range)")
    better = total = 0
    for i, c in enumerate(cards):
        for kind, v in tb.variants(c, i).items():
            for axis in (0, 90):
                fg, fr = grade_of(tb.render(v, 0, axis, "grey", i)[0])
                if fg is None:
                    continue
                for th in (8, 12, 16):
                    g, r = grade_of(tb.render(v, th, axis, "grey", i)[0])
                    if g is None:
                        print(f"{i:>5}{kind:>7}{axis:>5}{th:>5}   {fg} {fr}   refused")
                        continue
                    total += 1
                    better += g > fg
                    print(f"{i:>5}{kind:>7}{axis:>5}{th:>5}   {fg} {fr}   {g} {r}{'   <-- BETTER than flat' if g > fg else ''}", flush=True)
    print(f"tilted graded better than flat: {better} of {total}")


if __name__ == "__main__":
    main()
