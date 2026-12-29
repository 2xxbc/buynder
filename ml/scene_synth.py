"""Test scenes made from reference photos: the card cut out along its marked outline, the table with the card taken away (the table colour
fitted from the pixels around it), and the card put back at any angle / place / on any other table photo. The true corners are known
exactly, so the card finder can be marked against them. Used by find_bench.py (--scenes) and the tests. Photos never leave the machine.
"""
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

CARD_W, CARD_H = 63.0, 88.0
RADIUS = 3.0 / 63.0                      # corner radius as a share of the card width (3 mm of 63)


def _poly_basis(x, y, deg=3):
    cols = [x ** i * y ** j for i in range(deg + 1) for j in range(deg + 1 - i)]
    return np.stack(cols, axis=-1)


def table_only(img, quad, grow=1.10, feather=14, seed=1):
    """The photo with the card (and its shadow) painted out by a smooth fit of the table around it, plus the table's own noise."""
    a = np.asarray(img.convert("RGB")).astype(np.float32)
    h, w = a.shape[:2]
    q = np.array(quad, float)
    c = q.mean(axis=0)
    big = [tuple(c + (p - c) * grow + (p - c) / max(1e-6, np.hypot(*(p - c))) * 12) for p in q]
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).polygon(big, fill=255)
    hole = np.asarray(m) > 0
    ys, xs = np.mgrid[0:h:6, 0:w:6]
    keep = ~hole[ys, xs]
    X = _poly_basis(xs[keep] / w - 0.5, ys[keep] / h - 0.5)
    allx, ally = np.meshgrid(np.arange(w) / w - 0.5, np.arange(h) / h - 0.5)
    B = _poly_basis(allx, ally)
    out = a.copy()
    rng = np.random.default_rng(seed)
    soft = np.asarray(m.filter(ImageFilter.GaussianBlur(feather)), dtype=np.float32)[..., None] / 255.0
    for ch in range(3):
        coef, *_ = np.linalg.lstsq(X, a[ys, xs][keep][:, ch], rcond=None)
        fit = B @ coef
        resid = a[ys, xs][keep][:, ch] - X @ coef
        fill = fit + rng.normal(0, float(resid.std()) * 0.8, fit.shape)
        out[..., ch] = a[..., ch] * (1 - soft[..., 0]) + fill * soft[..., 0]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8))


def card_cutout(img, quad, width=945):
    """The card as a flat RGBA picture (rounded corners cut out), long side up, from its 4 corners [TL, TR, BR, BL] (any card orientation:
    the long side of the quad becomes the height)."""
    q = [tuple(map(float, p)) for p in quad]
    top = math.hypot(q[1][0] - q[0][0], q[1][1] - q[0][1])
    left = math.hypot(q[3][0] - q[0][0], q[3][1] - q[0][1])
    if top > left:                                   # the quad's first side is the long one: turn the corner order a quarter
        q = [q[1], q[2], q[3], q[0]]
    wd, ht = width, int(round(width * CARD_H / CARD_W))
    # perspective (4 point) transform, flat -> photo, as PIL wants it (output pixel -> source pixel)
    src = np.array(q, float)
    dst = np.array([[0, 0], [wd, 0], [wd, ht], [0, ht]], float)
    A = []
    for (x, y), (u, v) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); A.append([0, 0, 0, x, y, 1, -v * x, -v * y])
    coef = np.linalg.solve(np.array(A), src.reshape(-1))
    flat = img.convert("RGB").transform((wd, ht), Image.PERSPECTIVE, tuple(coef), Image.BICUBIC)
    mask = Image.new("L", (wd * 4, ht * 4), 0)
    r = RADIUS * wd * 4
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, wd * 4 - 1, ht * 4 - 1), radius=r, fill=255)
    mask = mask.resize((wd, ht), Image.LANCZOS)
    flat.putalpha(mask)
    return flat


def place(table, card, centre, angle, width_px, shadow=0.25, margin=0.06):
    """Put the flat card on the table photo, its centre at `centre` (px), turned `angle` degrees counter-clockwise, `width_px` wide.
    -> (photo, [TL, TR, BR, BL] true corners in photo px for the card's own corners, or None when the card would be cut off)."""
    tw, th = table.size
    s = width_px / card.size[0]
    cd = card.resize((max(2, int(card.size[0] * s)), max(2, int(card.size[1] * s))), Image.LANCZOS)
    w, h = cd.size
    t = math.radians(angle)
    c, sn = math.cos(t), math.sin(t)
    W, H = int(abs(w * c) + abs(h * sn)) + 2, int(abs(w * sn) + abs(h * c)) + 2
    rot = cd.rotate(angle, expand=True, resample=Image.BICUBIC)
    ox, oy = int(round(centre[0] - rot.size[0] / 2)), int(round(centre[1] - rot.size[1] / 2))
    corners = []
    for px, py in ((0, 0), (w, 0), (w, h), (0, h)):
        x, y = px - w / 2, py - h / 2
        corners.append((ox + rot.size[0] / 2 + x * c + y * sn, oy + rot.size[1] / 2 - x * sn + y * c))
    m = margin * min(tw, th)                         # a person leaves some table around the card: all four corners well inside the photo
    if any(x < m or y < m or x > tw - m or y > th - m for x, y in corners):
        return None, None
    out = table.convert("RGB").copy()
    if shadow:
        sh = Image.new("L", out.size, 0)
        sh.paste(rot.split()[3], (ox + int(0.012 * width_px), oy + int(0.012 * width_px)))
        sh = sh.filter(ImageFilter.GaussianBlur(0.012 * width_px))
        arr = np.asarray(out).astype(np.float32) * (1 - shadow * np.asarray(sh)[..., None] / 255.0)
        out = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    out.paste(rot.convert("RGB"), (ox, oy), rot.split()[3])
    return out, corners
