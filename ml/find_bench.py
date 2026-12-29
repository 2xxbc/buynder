"""Finding-the-card bench: does the outline land on the real card in every way a person might send the photo?

  python find_bench.py DIR [--names a,b] [--gt gt.json] [--out rows.jsonl] [--variants quick|all] [--level]

DIR holds photos named <card>-front.* / <card>-back.* (owner photos stay out of git; this script only reads them).
Variants: raw / JPEG q92 / q80, turned 0/90/180/270, tilted +-5/10/15 degrees.
gt.json: {"name": [[x,y]*4 hand-marked card corners as 0..1 of the original photo]}; each variant's found outline is compared with the
hand-marked corners carried through the same turn/tilt. Exit status 1 when a photo is not found, or an outline is further off than TOL of the card width.
"""
import sys, os, io, json, math, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image, ImageOps
import grading as g

TOL = 0.025          # worst corner may be this far off, as a share of the card's short side


def border_colour(im):
    a = np.asarray(im.resize((64, 64)))
    ring = np.concatenate([a[0], a[-1], a[:, 0], a[:, -1]])
    return tuple(int(v) for v in np.median(ring, axis=0))


def turn(im, deg, fill=None):
    """Turn like PIL (counter-clockwise, canvas grows). A turn that is not a multiple of 90 is filled by stretching the photo's own
    outermost table pixels outwards (plain table, no mirrored card, no hard fill edge). Returns image and the function carrying a source point (px) to it."""
    w, h = im.size
    if deg % 90 == 0:
        out = im.rotate(deg, expand=True) if deg else im
    else:
        t = math.radians(deg)
        W, H = int(abs(w * math.cos(t)) + abs(h * math.sin(t))), int(abs(w * math.sin(t)) + abs(h * math.cos(t)))
        p = int(0.6 * max(W, H))
        a = np.pad(np.asarray(im), ((p, p), (p, p), (0, 0)), mode="edge")
        big = Image.fromarray(a).rotate(deg, resample=Image.BICUBIC)
        cx, cy = big.size[0] // 2, big.size[1] // 2
        out = big.crop((cx - W // 2, cy - H // 2, cx - W // 2 + W, cy - H // 2 + H))
    W, H = out.size
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)

    def fwd(p):
        x, y = p[0] - w / 2, p[1] - h / 2
        return (W / 2 + x * c + y * s, H / 2 - x * s + y * c)
    return out, fwd


def jpeg(im, q):
    if not q:
        return im
    b = io.BytesIO(); im.save(b, "JPEG", quality=q); b.seek(0)
    return Image.open(b).convert("RGB")


def worst_err(found, truth):
    """found/truth: 4 (x,y) px each. Best cyclic match; worst corner error over the card's short side."""
    t = np.array(truth, float)
    side = min(np.linalg.norm(t[0] - t[1]), np.linalg.norm(t[1] - t[2]), np.linalg.norm(t[2] - t[3]), np.linalg.norm(t[3] - t[0]))
    f = np.array(found, float)
    best = min(np.max(np.linalg.norm(np.roll(f, k, axis=0) - t, axis=1)) for k in range(4))
    return best / side


def variants(mode):
    out = []
    for deg in (0, 90, 180, 270):
        out.append(("turn%d" % deg, deg))
    if mode == "all":
        for deg in (5, -5, 10, -10, 15, -15):
            out.append(("tilt%+d" % deg, deg))
    return out


def run_one(path, name, gt, mode, level, fmts):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    im.thumbnail((1600, 1600))                      # what analyze() works on
    fill = border_colour(im)
    rows = []
    for vname, deg in variants(mode):
        base, fwd = turn(im, deg)
        for fmt in fmts:
            ph = jpeg(base, fmt)
            res = g.analyze(ph, None, level=level)
            row = {"name": name, "variant": vname, "fmt": "raw" if not fmt else "q%d" % fmt, "ok": res["ok"],
                   "codes": [p["code"] for p in res["problems"]], "side": res.get("side")}
            quad = res.get("quad") or res.get("outline")
            W, H = ph.size
            if quad:
                row["found"] = True
                if gt and name in gt:
                    truth = [fwd((x * im.size[0], y * im.size[1])) for x, y in gt[name]]
                    f = [(x * W, y * H) for x, y in quad]
                    row["err"] = round(float(worst_err(f, truth)), 4)
            else:
                row["found"] = "no_card" not in row["codes"]
            rows.append(row)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir"); ap.add_argument("--names"); ap.add_argument("--gt"); ap.add_argument("--out")
    ap.add_argument("--variants", default="quick"); ap.add_argument("--level", action="store_true")
    ap.add_argument("--fmts", default="0,92,80")
    a = ap.parse_args()
    gt = json.load(open(a.gt)) if a.gt else None
    fmts = [int(x) for x in a.fmts.split(",")]
    files = sorted(f for f in os.listdir(a.dir) if "-front." in f or "-back." in f)
    if a.names:
        want = set(a.names.split(","))
        files = [f for f in files if f.rsplit(".", 1)[0] in want]
    bad = 0
    sink = open(a.out, "a") if a.out else None
    for f in files:
        name = f.rsplit(".", 1)[0]
        for row in run_one(os.path.join(a.dir, f), name, gt, a.variants, a.level, fmts):
            line = json.dumps(row)
            print(line, flush=True)
            if sink:
                sink.write(line + "\n"); sink.flush()
            if not row["found"] or row.get("err", 0) > TOL:
                bad += 1
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
