"""Scene bench: every reference card put on every reference table at several angles, upright and sideways, raw and JPEG, then the finder is marked.

  python scene_bench.py DIR GT.json [--cards a,b] [--tables x,y] [--angles 0,5,-10,90,...] [--fmts 0,80] [--out rows.jsonl] [--own]

DIR: the photos (<card>-front.* / <card>-back.*); GT.json: {"name": 4 marked corners as 0..1 of the photo}. --own puts each card back on its own table only.
Exit status 1 when any scene is not found or the outline is more than TOL (share of the card's short side) off.
"""
import sys, os, io, json, math, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image, ImageOps
import grading as g
import scene_synth as ss
from find_bench import worst_err, jpeg, TOL

_cache = {}


def load(dirn, name):
    p = [f for f in os.listdir(dirn) if f.rsplit(".", 1)[0] == name][0]
    im = ImageOps.exif_transpose(Image.open(os.path.join(dirn, p))).convert("RGB")
    im.thumbnail((1600, 1600))
    return im


def table_of(dirn, name, gt):
    if name not in _cache:
        im = load(dirn, name)
        q = [(x * im.size[0], y * im.size[1]) for x, y in gt[name]]
        _cache[name] = ss.table_only(im, q)
    return _cache[name]


def card_of(dirn, name, gt):
    key = "c:" + name
    if key not in _cache:
        im = load(dirn, name)
        q = [(x * im.size[0], y * im.size[1]) for x, y in gt[name]]
        short = min(math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1]), math.hypot(q[3][0] - q[0][0], q[3][1] - q[0][1]))
        _cache[key] = (ss.card_cutout(im, q), short)
    return _cache[key]


def scene(dirn, gt, card, table, angle, fill=0.0):
    cd, short = card_of(dirn, card, gt)
    tb = table_of(dirn, table, gt)
    tw, th = tb.size
    width = short
    while width > 0.2 * min(tw, th):
        ph, corners = ss.place(tb, cd, (tw / 2, th / 2), angle, width)
        if ph is not None:
            return ph, corners
        width *= 0.9
    return None, None


def find_only(photo, level=False):
    """What analyze() does before the measurements: the finder and the trust test. -> (result-like dict, outline as 0..1 fractions or None)."""
    photo = photo.convert("RGB").copy()
    photo.thumbnail((1600, 1600))
    found = g.find_card(photo, level)
    w, h = photo.size
    if not found or not g.edges_trusted(photo, found[0]):
        return {"ok": False, "problems": [{"code": "no_card"}]}, None
    return {"ok": True, "problems": []}, [[x / w, y / h] for x, y in found[0]]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dir"); ap.add_argument("gt"); ap.add_argument("--cards"); ap.add_argument("--tables")
    ap.add_argument("--angles", default="0,5,-10,15,90,97,-83,180,270"); ap.add_argument("--fmts", default="0")
    ap.add_argument("--out"); ap.add_argument("--own", action="store_true"); ap.add_argument("--level", action="store_true"); ap.add_argument("--find-only", action="store_true", help="only the card finder (half the time): found + outline")
    a = ap.parse_args()
    gt = json.load(open(a.gt))
    cards = a.cards.split(",") if a.cards else sorted(gt)
    tables = a.tables.split(",") if a.tables else ["rotom2-back", "jellicent-front", "mew-back", "dunsparce-back", "pikachu-back", "wishiwashi-front"]
    angles = [float(x) for x in a.angles.split(",")]
    fmts = [int(x) for x in a.fmts.split(",")]
    sink = open(a.out, "a") if a.out else None
    bad = 0
    for card in cards:
        for table in ([card] if a.own else tables):
            for ang in angles:
                ph, corners = scene(a.dir, gt, card, table, ang)
                if ph is None:
                    continue
                for fmt in fmts:
                    p = jpeg(ph, fmt)
                    if a.find_only:
                        res, quad = find_only(p, a.level)
                    else:
                        res = g.analyze(p, None, level=a.level)
                        quad = res.get("quad") or res.get("outline")
                    row = {"card": card, "table": table, "angle": ang, "fmt": "raw" if not fmt else "q%d" % fmt, "ok": res["ok"],
                           "codes": [x["code"] for x in res["problems"]], "found": bool(quad)}
                    if quad:
                        W, H = p.size
                        row["err"] = round(float(worst_err([(x * W, y * H) for x, y in quad], corners)), 4)
                    line = json.dumps(row)
                    print(line, flush=True)
                    if sink:
                        sink.write(line + "\n"); sink.flush()
                    if not row["found"] or row.get("err", 0) > TOL:
                        bad += 1
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
