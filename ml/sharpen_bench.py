"""Do phone-style sharpened copies change the grade of WORN cards? Owner batch 1228 (13 cards, front+back): as sent vs camera-like copies, same pipeline as the site
(analyze each side with level on, then grade_combine.combine). Owner photos stay out of git.
  python sharpen_bench.py [--cards 1,3,5] [--variants asis,cam,cam_hard] [--out rows.jsonl]
cam      = long side 1440, UnsharpMask radius 2, 180 %, JPEG 92   (the same "cam" as pairs_table.py)
cam_hard = a phone's strongest HDR/sharpen: UnsharpMask radius 3, 300 % plus local contrast, JPEG 85 (halos around every edge)"""
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))
from PIL import Image, ImageFilter, ImageOps  # noqa: E402

import grade_combine as gc  # noqa: E402
import grading as g  # noqa: E402

B = os.path.expanduser("~/scan-samples/owner-batch-1228/")
COND = {1: "heavily damaged", 2: "near mint", 3: "heavily damaged", 4: "near mint", 5: "heavily damaged", 6: "near mint", 7: "near mint", 8: "near mint", 9: "LP+",
        10: "near mint", 11: "near mint", 12: "near mint", 13: "damaged (5?)"}


def load(path):
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def variant(im, name):
    if name == "asis":
        return im
    c = im.copy()
    c.thumbnail((1440, 1440))
    if name == "cam":
        c = c.filter(ImageFilter.UnsharpMask(2, 180, 0))
        q = 92
    else:
        c = c.filter(ImageFilter.UnsharpMask(3, 300, 0)).filter(ImageFilter.UnsharpMask(25, 60, 0))
        q = 85
    b = io.BytesIO()
    c.save(b, "JPEG", quality=q)
    return Image.open(io.BytesIO(b.getvalue())).convert("RGB")


def grade(front, back):
    f, bk = g.analyze(front, "front", level=True), g.analyze(back, "back", level=True)
    for r in (f, bk):
        if not r.get("ok"):
            return {"refused": [p["code"] for p in r.get("problems", [])]}
    res = gc.combine(f, bk)
    return {"grade": res["grade"], "range": res["range"], "sub": {k: v["score"] for k, v in res["subscores"].items()}, "crease": bool(res.get("crease") and res["crease"]["suspected"])}


def main():
    cards = [int(x) for x in sys.argv[sys.argv.index("--cards") + 1].split(",")] if "--cards" in sys.argv else list(range(1, 14))
    vars_ = sys.argv[sys.argv.index("--variants") + 1].split(",") if "--variants" in sys.argv else ["asis", "cam", "cam_hard"]
    files = sorted(os.listdir(B), key=lambda f: int(f.split("_")[1]))
    for n in cards:
        front, back = load(B + files[2 * (n - 1)]), load(B + files[2 * (n - 1) + 1])
        for v in vars_:
            row = {"card": n, "condition": COND[n], "variant": v, **grade(variant(front, v), variant(back, v))}
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
