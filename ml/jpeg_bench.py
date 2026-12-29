#!/usr/bin/env python3
"""Does a photo give the same answer as raw pixels and as the JPEG copies a phone sends? (ML venv.)
Run:  python jpeg_bench.py DIRECTORY [--qualities 92,80] [--rotate 0,90]
For every image in DIRECTORY (front/back from the file name: ...-front / ...-back), analyze() runs on the raw picture and on JPEG copies, turned as asked.
A row is flagged DIFF when the copies disagree with the raw one: found / not found, a different problem, or centering that moves by more than 3 points."""
import argparse
import io
import os
import sys

from PIL import Image, ImageOps

import grading


def jpeg(im, q):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=q)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def summary(r):
    if not r["ok"]:
        return ("no", tuple(p["code"] for p in r["problems"]))
    c = r.get("centering") or {}
    return ("ok", r.get("side"), c.get("lr"), c.get("tb"))


def same(a, b):
    """Same answer: found or not found (and why), the same side, and a centering that, where both copies give one, is within 3 points.
    A centering that one copy reads and the other calls 'not measured' is listed as a note, not a failure: 'not checked' is the safe answer."""
    if a[0] != b[0] or a[1] != b[1]:
        return False
    if a[0] == "ok":
        for x, y in ((a[2], b[2]), (a[3], b[3])):
            if x is not None and y is not None and abs(x[0] - y[0]) > 3:
                return False
    return True


def note(a, b):
    return a[0] == "ok" and b[0] == "ok" and any((x is None) != (y is None) for x, y in ((a[2], b[2]), (a[3], b[3])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("directory")
    ap.add_argument("--qualities", default="92,80")
    ap.add_argument("--rotate", default="0,90")
    ap.add_argument("--only", default="", help="only file names containing this text (comma separated)")
    args = ap.parse_args()
    qs = [int(q) for q in args.qualities.split(",")]
    rots = [int(r) for r in args.rotate.split(",")]
    names = sorted(f for f in os.listdir(args.directory) if f.lower().endswith((".webp", ".jpg", ".jpeg", ".png")) and ("front" in f or "back" in f) and (not args.only or any(o in f for o in args.only.split(","))))
    bad = 0
    for name in names:
        side = "front" if "front" in name else "back"
        base = ImageOps.exif_transpose(Image.open(os.path.join(args.directory, name))).convert("RGB")
        for rot in rots:
            im = base.rotate(rot, expand=True) if rot else base
            raw = summary(grading.analyze(im, side))
            row = [f"raw {raw}"]
            flag = ""
            for q in qs:
                s = summary(grading.analyze(jpeg(im, q), side))
                row.append(f"q{q} {'same' if same(raw, s) and not note(raw, s) else ('same, centering read on only one copy' if same(raw, s) else s)}")
                if not same(raw, s):
                    flag = "   <-- DIFF"
                    bad += 1
            print(f"{name:28} rot{rot:<3}", " | ".join(row), flag, flush=True)
    print(f"{bad} copies disagree with their raw picture")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
