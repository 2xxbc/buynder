"""First-try pass rate of the photo gate for a card lined up with the camera's outline: real owner cards pasted at the outline (camera_frames.frame, RGB,
JPEG like a phone), sent through analyze() with the outline as the hint, exactly as the page does. Prints one JSON line per photo and a summary.
   python camera_pass_rate.py [--cards N] [--sizes 1280x960,960x720] ; GUIDE_H / GUIDE_W change the outline for a what-if."""
import io
import json
import os
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import camera_frames as cf  # noqa: E402
import grading as g  # noqa: E402
from PIL import Image  # noqa: E402

SCENES = [("exact", 1.0, 0, 0, 0), ("small", 0.93, 0, 0, 0), ("big", 1.05, 0, 0, 0), ("shift", 1.0, 0.012, -0.012, 0), ("turn4", 0.97, 0, 0, 4)]


def one(job):
    name, path, fw, fh, scene = job
    card, table = cf.straighten(path)
    if card is None:
        return {"card": name, "skip": True}
    sc, scale, dx, dy, turn = scene
    img = cf.frame(card, table, fw, fh, scale, dx, dy, turn, rgb=True)
    b = io.BytesIO()
    img.save(b, "JPEG", quality=88)
    photo = Image.open(io.BytesIO(b.getvalue())).convert("RGB")
    bx, by, bw, bh = cf.guide_box(fw, fh)
    hint = [(bx, by), (bx + bw, by), (bx + bw, by + bh), (bx, by + bh)]
    side = "back" if name.endswith("back") else "front"
    r = g.analyze(photo, side, level=True, hint=hint)
    return {"card": name, "size": f"{fw}x{fh}", "scene": sc, "ok": bool(r.get("ok")), "codes": [p["code"] for p in r.get("problems", [])]}


def main():
    n = int(sys.argv[sys.argv.index("--cards") + 1]) if "--cards" in sys.argv else 26
    sizes = [tuple(map(int, s.split("x"))) for s in (sys.argv[sys.argv.index("--sizes") + 1] if "--sizes" in sys.argv else "1280x960,960x1280").split(",")]
    B = cf.HOME + "owner-batch-1228/"
    files = sorted(os.listdir(B), key=lambda f: int(f.split("_")[1]))
    cards = [(f"batch{k // 2 + 1}-{'front' if k % 2 == 0 else 'back'}", B + files[k]) for k in range(min(n, len(files)))]
    jobs = [(nm, p, fw, fh, sc) for nm, p in cards for fw, fh in sizes for sc in SCENES]
    out = []
    with Pool(3) as pool:
        for r in pool.imap_unordered(one, jobs, chunksize=2):
            out.append(r)
            print(json.dumps(r), flush=True)
    done = [r for r in out if not r.get("skip")]
    print("SUMMARY", len(done), "photos, first-try pass", sum(r["ok"] for r in done), f"({round(100 * sum(r['ok'] for r in done) / max(1, len(done)))}%)")
    codes = {}
    for r in done:
        for c in r["codes"]:
            codes[c] = codes.get(c, 0) + 1
    print("PROBLEMS", codes)


if __name__ == "__main__":
    main()
