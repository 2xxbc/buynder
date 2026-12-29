"""Camera-like frames for the live "full card in view" check (feature/easy-camera): a real card from the owner's photos (straightened with the grader's own
finder) is pasted onto a table-coloured frame at the position of the camera's outline, at a chosen scale / shift / turn, then shrunk to the 160 px grey
sample the page uses. Writes frames.bin (uint8, w*h each) and frames.json (what each frame is) for frame_check.mjs. Owner photos are only read, never copied
into the repo.   python camera_frames.py OUTDIR [--landscape-only]"""
import json
import os
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import grading as g  # noqa: E402

CARD_W, CARD_H = 630, 880
HOME = os.path.expanduser("~/scan-samples/")
SAMPLE_W = 160


def guide_box(w, h):                              # the same rule as guideBox() in camera.js (margins widened in this branch: see MAX_*)
    card = 63 / 88
    bh = float(os.environ.get("GUIDE_H", "0.8"))
    bw = (h * bh * card) / w
    cap = float(os.environ.get("GUIDE_W", "0.9"))
    if bw > cap:
        bw = cap
        bh = (w * bw) / card / h
    return (1 - bw) / 2, (1 - bh) / 2, bw, bh


def straighten(path):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    im.thumbnail((1600, 1600))
    found = g.find_card(im)
    if not found or not g.edges_trusted(im, found[0]):
        return None, None
    quad = found[0]
    d = [(0, 0), (CARD_W, 0), (CARD_W, CARD_H), (0, CARD_H)]
    A, b = [], []
    for (x, y), (u, v) in zip(d, quad):
        A += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        b += [u, v]
    coef = np.linalg.solve(np.array(A, float), np.array(b, float))
    card = im.transform((CARD_W, CARD_H), Image.PERSPECTIVE, coef, Image.BICUBIC)
    a = np.asarray(im)
    ring = np.concatenate([a[:20, :].reshape(-1, 3), a[-20:, :].reshape(-1, 3), a[:, :20].reshape(-1, 3), a[:, -20:].reshape(-1, 3)])
    table = tuple(int(v) for v in np.median(ring, 0))
    return card, table


def frame(card, table, fw, fh, scale, dx, dy, turn, rgb=False):
    """The card at the outline's place times scale, moved by (dx, dy) of the frame, turned by `turn` degrees."""
    bx, by, bw, bh = guide_box(fw, fh)
    cw, ch = bw * fw * scale, bh * fh * scale
    c = card.resize((max(8, int(cw)), max(8, int(ch))), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", c.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, c.size[0] - 1, c.size[1] - 1), radius=int(c.size[0] * 0.05), fill=255)
    c.putalpha(mask)
    if turn:
        c = c.rotate(turn, expand=True, resample=Image.BICUBIC)
    img = Image.new("RGB", (fw, fh), table)
    cx, cy = (bx + bw / 2 + dx) * fw, (by + bh / 2 + dy) * fh
    img.paste(c, (int(cx - c.size[0] / 2), int(cy - c.size[1] / 2)), c)
    img = img.filter(ImageFilter.GaussianBlur(0.8))
    if rgb:
        arr = np.asarray(img, dtype=np.float32) + np.random.default_rng(1).normal(0, 1.5, (fh, fw, 3))
        return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    arr = np.asarray(img.convert("L"), dtype=np.float32) + np.random.default_rng(1).normal(0, 1.5, (fh, fw))
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def sample(img):
    h = round(img.size[1] * SAMPLE_W / img.size[0])
    return np.asarray(img.resize((SAMPLE_W, h), Image.BOX), dtype=np.uint8)


def main(out):
    os.makedirs(out, exist_ok=True)
    B = HOME + "owner-batch-1228/"
    files = sorted(os.listdir(B), key=lambda f: int(f.split("_")[1]))
    O = HOME + "owner-grade-1226/"
    cards = {}
    for k in range(13):
        cards[f"batch{k + 1}-front"] = B + files[2 * k]
        cards[f"batch{k + 1}-back"] = B + files[2 * k + 1]
    for n in ("rotom2-front", "rotom2-back", "jellicent-front", "jellicent-back", "mew-front", "mew-back", "slurpuff-back"):
        for ext in (".webp", ".jpg"):
            if os.path.exists(O + n + ext):
                cards[n] = O + n + ext
    scenes = [("exact", 1.0, 0, 0, 0), ("small", 0.93, 0, 0, 0), ("big", 1.05, 0, 0, 0), ("shift", 1.0, 0.012, -0.012, 0), ("turn4", 0.97, 0, 0, 4),
              ("far", 0.7, 0, 0, 0), ("close", 1.18, 0, 0, 0), ("closer", 1.4, 0, 0, 0), ("cut_top", 1.0, 0, -0.16, 0), ("cut_left", 1.0, -0.2, 0, 0),
              ("cut_bottom", 1.0, 0, 0.16, 0), ("cut_right", 1.0, 0.2, 0, 0), ("cut_corner", 1.0, 0.12, 0.1, 0), ("huge", 2.0, 0, 0, 0), ("none", None, 0, 0, 0)]
    shapes = [(960, 720, "landscape"), (720, 960, "portrait")]
    manifest, blob = [], bytearray()
    for name, path in cards.items():
        card, table = straighten(path)
        if card is None:
            print("skip", name, flush=True)
            continue
        for fw, fh, orient in shapes:
            for sc, scale, dx, dy, turn in scenes:
                img = frame(card, table, fw, fh, scale, dx, dy, turn) if scale else Image.fromarray(np.full((fh, fw), int(np.mean(table)), np.uint8))
                a = sample(img)
                manifest.append({"card": name, "shape": orient, "scene": sc, "w": a.shape[1], "h": a.shape[0], "offset": len(blob), "box": guide_box(fw, fh)})
                blob += a.tobytes()
        print("done", name, flush=True)
    open(os.path.join(out, "frames.bin"), "wb").write(bytes(blob))
    json.dump(manifest, open(os.path.join(out, "frames.json"), "w"))


if __name__ == "__main__":
    main(sys.argv[1])
