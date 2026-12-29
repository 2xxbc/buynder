"""Before/after table: every owner pair, as sent, turned, tilted, as JPEG copies and as camera-like copies; one JSON line per (pair, variant).

  python pairs_table.py ROOT DIR GT.json [--pairs a,b] [--variants asis,t90,...] [--fmts 0,92,80]

ROOT = the checkout whose code is tested (ml/ and grade_combine.py are read from it), DIR = the owner photos (never committed), GT.json as in find_bench.py.
Tilted copies are made by lifting each card off its own table and putting it back at the angle (scene_synth.py), so the table around it is real.
Camera-like copies: long side 1440, strong sharpening (UnsharpMask radius 2, 180 %), JPEG 92 ("cam"); half the light with noise ("dark").
"""
import sys, os, io, json, math, argparse

ROOT = os.path.abspath(sys.argv[1])
sys.path.insert(0, os.path.join(ROOT, "ml")); sys.path.insert(0, ROOT)
sys.path.append(os.path.dirname(os.path.abspath(__file__)))          # (the helpers live next to this script, so an older checkout can be measured too)
import numpy as np
from PIL import Image, ImageOps, ImageFilter
import grading as g
import grade_combine as gc
import scene_synth as ss
from find_bench import jpeg, worst_err

PAIRS = ["rotom2", "wishiwashi", "jellicent", "slurpuff", "dunsparce", "mew", "pikachu", "rotom3"]


def load(dirn, name):
    p = [f for f in os.listdir(dirn) if f.rsplit(".", 1)[0] == name][0]
    im = ImageOps.exif_transpose(Image.open(os.path.join(dirn, p))).convert("RGB")
    im.thumbnail((1600, 1600))
    return im


def variant_photo(dirn, gt, name, var):
    """-> (photo, true corners in that photo or None)."""
    im = load(dirn, name)
    q = [(x * im.size[0], y * im.size[1]) for x, y in gt[name]]
    if var == "asis":
        return im, q
    if var in ("t90", "t180", "t270"):
        deg = int(var[1:])
        out, fwd = _turn(im, deg)
        return out, [fwd(p) for p in q]
    if var in ("tilt+7", "tilt-13"):
        tb = ss.table_only(im, q)
        cd = ss.card_cutout(im, q)
        short = min(math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]), math.hypot(q[3][0] - q[0][0], q[3][1] - q[0][1]))
        long_h = math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]) > math.hypot(q[3][0] - q[0][0], q[3][1] - q[0][1])
        base = 90 if long_h else 0
        ang = base + (7 if var == "tilt+7" else -13)
        width = short
        while width > 0.2 * min(im.size):
            ph, c = ss.place(tb, cd, (im.size[0] / 2, im.size[1] / 2), ang, width)
            if ph is not None:
                return ph, c
            width *= 0.92
        return None, None
    if var == "cam":
        c = im.copy(); c.thumbnail((1440, 1440)); k = c.size[0] / im.size[0]
        c = c.filter(ImageFilter.UnsharpMask(2, 180, 0))
        return jpeg(c, 92), [(x * k, y * k) for x, y in q]
    if var == "dark":
        a = np.asarray(im).astype(np.float32) * 0.5 + np.random.default_rng(1).normal(0, 5, (im.size[1], im.size[0], 3))
        return Image.fromarray(a.clip(0, 255).astype(np.uint8)), q
    raise ValueError(var)


def _turn(im, deg):
    w, h = im.size
    out = im.rotate(deg, expand=True)
    W, H = out.size
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return out, lambda p: (W / 2 + (p[0] - w / 2) * c + (p[1] - h / 2) * s, H / 2 - (p[0] - w / 2) * s + (p[1] - h / 2) * c)


def run(dirn, gt, pair, var, fmt, level):
    res, errs = {}, {}
    for side in ("front", "back"):
        ph, truth = variant_photo(dirn, gt, f"{pair}-{side}", var)
        if ph is None:
            return {"pair": pair, "variant": var, "fmt": fmt, "skipped": "card would be cut off"}
        if var not in ("cam",):
            ph = jpeg(ph, fmt or None)
        r = g.analyze(ph, side, level=level)
        res[side] = r
        quad = r.get("quad") or r.get("outline")
        if quad and truth:
            W, H = ph.size
            errs[side] = round(float(worst_err([(x * W, y * H) for x, y in quad], truth)), 3)
    row = {"pair": pair, "variant": var, "fmt": "q%d" % fmt if fmt else "raw", "level": level, "err": errs,
           "why": {s: ("ok" if r["ok"] else ",".join(p["code"] for p in r["problems"])) for s, r in res.items()}}
    if all(r["ok"] for r in res.values()):
        c = gc.combine(res["front"], res["back"])
        row.update(grade=c["grade"], range=c["range"], conf=c["confidence"], sub={k: v["score"] for k, v in c["subscores"].items()})
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root"); ap.add_argument("dir"); ap.add_argument("gt")
    ap.add_argument("--pairs"); ap.add_argument("--variants", default="asis,t90,t180,t270,tilt+7,tilt-13,cam,dark")
    ap.add_argument("--fmts", default="0,92,80"); ap.add_argument("--no-level", action="store_true")
    a = ap.parse_args()
    gt = json.load(open(a.gt))
    for pair in (a.pairs.split(",") if a.pairs else PAIRS):
        for var in a.variants.split(","):
            for fmt in ([0] if var in ("cam", "dark") else [int(x) for x in a.fmts.split(",")]):
                print(json.dumps(run(a.dir, gt, pair, var, fmt, not a.no_level)), flush=True)


if __name__ == "__main__":
    main()
