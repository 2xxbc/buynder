"""Fake phone shots of a card from its reference picture, to measure and tune the scanner without waiting for photos.
A shot = busy dark background + (optional) top-loader sleeve + the card, rotated and tilted in perspective, with
glare streaks, blur, low light, a colour cast, a thumb at the bottom, and JPEG noise. `level` 1 (easy) .. 3 (hard)."""
import io
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter

PHOTO_W, PHOTO_H = 900, 1200


def _perspective_coeffs(src, dst):
    """Coefficients for Image.transform(PERSPECTIVE): maps output points (dst) to input points (src)."""
    A, B = [], []
    for (x, y), (u, v) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        A.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        B += [u, v]
    return np.linalg.solve(np.array(A, dtype=np.float64), np.array(B, dtype=np.float64)).tolist()


def background(rnd):
    base = rnd.randint(15, 60)
    bg = Image.new("RGB", (PHOTO_W, PHOTO_H), (base, base, base + rnd.randint(0, 15)))
    d = ImageDraw.Draw(bg)
    for _ in range(rnd.randint(25, 70)):                       # monitors, desk objects, keyboard keys
        x, y = rnd.randint(-20, PHOTO_W), rnd.randint(-20, PHOTO_H)
        w, h = rnd.randint(10, 160), rnd.randint(10, 120)
        c = rnd.randint(0, 150)
        d.rectangle((x, y, x + w, y + h), fill=(c, c, min(255, c + rnd.randint(0, 50))))
    return bg.filter(ImageFilter.GaussianBlur(rnd.uniform(1, 4)))


def glare(img, rnd, strength):
    over = Image.new("L", img.size, 0)
    d = ImageDraw.Draw(over)
    for _ in range(rnd.randint(1, 3)):                         # soft bright streaks and a hot spot
        if rnd.random() < 0.5:
            x = rnd.randint(0, img.width)
            d.polygon([(x, 0), (x + rnd.randint(40, 160), 0), (x + rnd.randint(-300, 100), img.height),
                       (x - rnd.randint(20, 120), img.height)], fill=int(255 * strength))
        else:
            cx, cy, r = rnd.randint(100, img.width - 100), rnd.randint(100, img.height - 100), rnd.randint(60, 220)
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=int(255 * strength))
    over = over.filter(ImageFilter.GaussianBlur(rnd.uniform(25, 60)))
    white = Image.new("RGB", img.size, (255, 255, 255))
    return Image.composite(white, img, over)


def _shelf(photo, rnd):
    """Horizontal shelf edges and a lighter wall, like a shop or a home shelf."""
    d = ImageDraw.Draw(photo)
    for _ in range(rnd.randint(1, 3)):
        y = rnd.randint(int(PHOTO_H * 0.1), PHOTO_H)
        c = rnd.randint(70, 190)
        d.rectangle((0, y, PHOTO_W, y + rnd.randint(8, 40)), fill=(c, int(c * 0.85), int(c * 0.65)))
    return photo.filter(ImageFilter.GaussianBlur(rnd.uniform(0.5, 2)))


def _shine(photo, rnd, strength):
    """Plastic-wrap shine: several thin bright diagonal bands with soft edges over the whole picture."""
    over = Image.new("L", photo.size, 0)
    d = ImageDraw.Draw(over)
    for _ in range(rnd.randint(2, 5)):
        x, w = rnd.randint(-200, photo.width), rnd.randint(15, 70)
        d.polygon([(x, 0), (x + w, 0), (x + w - 350, photo.height), (x - 350, photo.height)], fill=int(255 * strength * rnd.uniform(0.4, 1)))
    over = over.filter(ImageFilter.GaussianBlur(rnd.uniform(4, 12)))
    return Image.composite(Image.new("RGB", photo.size, (250, 250, 255)), photo, over)


def make_shot(card, seed, level=2, aspect=88 / 63, sleeve=None, shine=0.0, shelf=False):
    """aspect = height / width of the thing in the photo (a card 88/63; a box is taken from its own picture).
    sleeve=None keeps the old random sleeve; False = none (boxes). shine > 0 = plastic-wrap sheen (0..1). shelf = shelf lines."""
    rnd = random.Random(seed)
    photo = background(rnd)
    if shelf:
        photo = _shelf(photo, rnd)
    cw = int(PHOTO_W * rnd.uniform(0.55, 0.78))
    ch = int(cw * aspect)
    if ch > PHOTO_H * 0.9:                                     # tall or very wide product: fit the photo
        ch = int(PHOTO_H * 0.9)
        cw = int(ch / aspect)
    card = card.convert("RGBA" if card.mode == "RGBA" else "RGB").resize((cw, ch), Image.LANCZOS)   # an RGBA card keeps its (rounded) corners
    if (rnd.random() < 0.6 or level >= 2) if sleeve is None else sleeve:   # sleeve / top-loader: a clear rectangle slightly bigger
        pad = int(cw * 0.05)
        sleeve = Image.new("RGB", (cw + 2 * pad, ch + 2 * pad), (200, 205, 210))
        sleeve.paste(card, (pad, pad))
        sleeve = Image.blend(sleeve, Image.new("RGB", sleeve.size, (225, 230, 235)), 0.18)
        card, cw, ch = sleeve, sleeve.width, sleeve.height
    layer = Image.new("RGBA", (PHOTO_W, PHOTO_H), (0, 0, 0, 0))
    x0, y0 = (PHOTO_W - cw) // 2 + rnd.randint(-40, 40), (PHOTO_H - ch) // 2 + rnd.randint(-60, 40)
    # perspective tilt: move each corner a little; rotation by shifting corners around the centre
    j = {1: 0.03, 2: 0.07, 3: 0.12}[level]
    ang = math.radians(rnd.uniform(-6, 6) * level)
    corners = [(0, 0), (cw, 0), (cw, ch), (0, ch)]
    dst = []
    for (cx, cy) in corners:
        rx, ry = cx - cw / 2, cy - ch / 2
        px = rx * math.cos(ang) - ry * math.sin(ang) + cw / 2 + rnd.uniform(-j, j) * cw
        py = rx * math.sin(ang) + ry * math.cos(ang) + ch / 2 + rnd.uniform(-j, j) * ch
        dst.append((px + x0, py + y0))
    coeffs = _perspective_coeffs(corners, [(px - x0 + 0, py - y0 + 0) for px, py in dst])
    warped = card.convert("RGBA").transform((cw + 200, ch + 200), Image.PERSPECTIVE,
                                            _perspective_coeffs(corners, [(px - x0 + 100, py - y0 + 100) for px, py in dst]),
                                            Image.BICUBIC)
    photo.paste(warped.convert("RGB"), (x0 - 100, y0 - 100), warped.split()[3])
    if level >= 2:
        d = ImageDraw.Draw(photo)                              # a thumb at the bottom edge
        d.ellipse((rnd.randint(250, 450), PHOTO_H - 190, rnd.randint(520, 720), PHOTO_H + 90), fill=(95, 62, 48))
        photo = photo.filter(ImageFilter.GaussianBlur(0.6))
    if shine > 0:
        photo = _shine(photo, rnd, shine)
    if rnd.random() < {1: 0.3, 2: 0.6, 3: 0.9}[level]:
        photo = glare(photo, rnd, rnd.uniform(0.25, 0.55) * (0.6 + 0.2 * level))
    photo = ImageEnhance.Brightness(photo).enhance(rnd.uniform(0.9, 1.0) - 0.12 * (level - 1) * rnd.random() * 2)
    cast = [rnd.uniform(0.92, 1.08) for _ in range(3)]
    arr = np.asarray(photo, dtype=np.float32) * np.array(cast, dtype=np.float32)
    photo = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))
    blur = rnd.uniform(0, {1: 0.8, 2: 1.8, 3: 3.0}[level])
    if blur > 0.3:
        photo = photo.filter(ImageFilter.GaussianBlur(blur))
    buf = io.BytesIO()
    photo.save(buf, "JPEG", quality=rnd.randint(55, 90))
    return Image.open(io.BytesIO(buf.getvalue())).convert("RGB")
