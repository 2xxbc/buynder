"""Fake worn cards and fake phone shots for the grade-check bench (ML venv). Wear is made on clean reference pictures, with known amounts."""
import glob
import os
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import augment

W, H = 630, 880
CACHE = os.path.expanduser("~/buynder-ml/cache/poketrace")
HIRES = os.path.expanduser("~/buynder-ml/cache/hires")      # ml/fetch_hires.py: 1000 px pictures, a few hundred cards


def rounded(im, radius=30):
    """The card with real rounded corners (transparent outside), as it looks in a photo."""
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, im.width - 1, im.height - 1), radius=radius, fill=255)
    out = im.convert("RGBA")
    out.putalpha(m)
    return out


def on_table(card, color=(40, 36, 34)):
    """Flat RGB picture of a (rounded) card on a table-coloured background: what grading.straighten returns for a perfect photo."""
    bg = Image.new("RGB", card.size, color)
    bg.paste(card.convert("RGB"), (0, 0), card.split()[3] if card.mode == "RGBA" else None)
    return bg


def reference_cards(n, seed=1, hires=False, same_cards_low=False):
    """same_cards_low: the cards of the hi-res folder, but the small (about 320 px) pictures of them: for before/after on identical cards."""
    files = sorted(glob.glob(os.path.join(HIRES if hires or same_cards_low else CACHE, "*.img")))
    if same_cards_low:
        files = [os.path.join(CACHE, os.path.basename(f)) for f in files if os.path.exists(os.path.join(CACHE, os.path.basename(f)))]
    random.Random(seed).shuffle(files)
    out = []
    for f in files:
        try:
            im = Image.open(f).convert("RGB")
        except Exception:
            continue
        if im.size[0] >= (500 if hires else 200) and 1.35 < im.size[1] / im.size[0] < 1.45:
            out.append(rounded(im.resize((W, H), Image.LANCZOS)))
        if len(out) == n:
            break
    return out


def round_corners(card, radius):
    """The same card with a bigger corner radius (a blunted corner): the part cut off becomes transparent."""
    return rounded(card.convert("RGB"), radius)


def make_back():
    """A plain approximation of the Pokemon back: blue frame, lighter blue field with swirls, red and white ball."""
    im = Image.new("RGB", (W, H), (22, 46, 125))
    d = ImageDraw.Draw(im)
    d.rectangle((26, 26, W - 27, H - 27), fill=(52, 104, 196))
    rnd = random.Random(5)
    for _ in range(60):
        x, y, r = rnd.randint(40, W - 40), rnd.randint(40, H - 40), rnd.randint(30, 120)
        d.ellipse((x - r, y - r, x + r, y + r), outline=(44 + rnd.randint(0, 25), 92 + rnd.randint(0, 25), 180 + rnd.randint(0, 20)), width=3)
    d.rectangle((0, 0, 25, H), fill=(22, 46, 125)); d.rectangle((W - 26, 0, W, H), fill=(22, 46, 125))
    d.rectangle((0, 0, W, 25), fill=(22, 46, 125)); d.rectangle((0, H - 26, W, H), fill=(22, 46, 125))
    cx, cy, r = W // 2, H // 2, 110
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(235, 235, 235), outline=(20, 20, 30), width=8)
    d.pieslice((cx - r, cy - r, cx + r, cy + r), 180, 360, fill=(215, 40, 40), outline=(20, 20, 30), width=8)
    d.line((cx - r, cy, cx + r, cy), fill=(20, 20, 30), width=12)
    d.ellipse((cx - 34, cy - 34, cx + 34, cy + 34), fill=(245, 245, 245), outline=(20, 20, 30), width=10)
    return im


def make_back_art(seed=5):
    """A back that has what the real one has and a plain blue rectangle does not: a dark blue outer border, a blue field with soft swirls and
    thin light highlights on them, the red and white ball, and two big yellow POKEMON logos with a dark outline (the bottom one upside down).
    Still a drawing (no real artwork is stored in the repository), but its printed edges are what a scratch search has to cope with."""
    from PIL import ImageFont, ImageFilter
    rnd = random.Random(seed)
    im = Image.new("RGB", (W, H), (22, 46, 125))
    d = ImageDraw.Draw(im)
    field = Image.new("RGB", (W, H), (46, 90, 172))
    fd = ImageDraw.Draw(field)
    for _ in range(26):                                              # wide soft swirl bands
        cx, cy, r = rnd.randint(0, W), rnd.randint(0, H), rnd.randint(120, 380)
        fd.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(88 + rnd.randint(0, 40), 130 + rnd.randint(0, 40), 205), width=rnd.randint(14, 40))
    field = field.filter(ImageFilter.GaussianBlur(7))
    fd = ImageDraw.Draw(field)
    for _ in range(90):                                              # thin light highlights along the swirls, like the real print
        cx, cy, r = rnd.randint(0, W), rnd.randint(0, H), rnd.randint(80, 300)
        a0 = rnd.randint(0, 340)
        fd.arc((cx - r, cy - r, cx + r, cy + r), a0, a0 + rnd.randint(15, 60), fill=(150 + rnd.randint(0, 60), 180 + rnd.randint(0, 50), 235), width=rnd.choice([3, 4]))
    field = field.filter(ImageFilter.GaussianBlur(1.2))             # the real print's highlights are soft, not 1 px lines (those would be scratches)
    im.paste(field.crop((26, 26, W - 26, H - 26)), (26, 26))
    for fp in ("/usr/share/fonts/truetype/msttcorefonts/Impact.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(fp, 88)
            break
        except OSError:
            font = ImageFont.load_default()
    for flip in (False, True):
        logo = Image.new("RGBA", (W, 150), (0, 0, 0, 0))
        ld = ImageDraw.Draw(logo)
        ld.text((W // 2, 75), "POKEMON", font=font, fill=(255, 205, 0), anchor="mm", stroke_width=9, stroke_fill=(18, 44, 130))
        ld.text((W // 2, 75), "POKEMON", font=font, fill=(255, 205, 0), anchor="mm", stroke_width=0)
        if flip:
            logo = logo.rotate(180)
        im.paste(logo, (0, H - 190 if flip else 50), logo)
    d = ImageDraw.Draw(im)
    cx, cy, r = W // 2, H // 2, 110
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(235, 235, 235), outline=(20, 20, 30), width=8)
    d.pieslice((cx - r, cy - r, cx + r, cy + r), 180, 360, fill=(215, 40, 40), outline=(20, 20, 30), width=8)
    d.line((cx - r, cy, cx + r, cy), fill=(20, 20, 30), width=12)
    d.ellipse((cx - 34, cy - 34, cx + 34, cy + 34), fill=(245, 245, 245), outline=(20, 20, 30), width=10)
    return im


def shift_print(card, dx=0, dy=0):
    """Make the print sit dx px to the right and dy px down inside the card (known off-centre): move the picture, fill the gap with the edge colour."""
    alpha = card.split()[3] if card.mode == "RGBA" else None
    a = np.asarray(card.convert("RGB"), dtype=np.uint8)
    out = np.roll(np.roll(a, dx, axis=1), dy, axis=0).copy()
    edge = np.median(a[:6].reshape(-1, 3), axis=0).astype(np.uint8)
    if dx > 0: out[:, :dx] = a[:, :1]
    if dx < 0: out[:, dx:] = a[:, -1:]
    if dy > 0: out[:dy] = a[:1]
    if dy < 0: out[dy:] = a[-1:]
    res = Image.fromarray(out)
    if alpha is not None:
        res = res.convert('RGBA'); res.putalpha(alpha)
    return res


def whiten_edges(card, amount, seed):
    """amount 0..1: random white nicks along all four edges (share of the edge length and depth grow with amount)."""
    rnd = random.Random(seed)
    im = card.convert('RGB')
    d = ImageDraw.Draw(im)
    for _ in range(int(40 * amount)):
        side = rnd.choice("tblr")
        L, depth = rnd.randint(8, 40), rnd.randint(2, 7)
        if side in "tb":
            x = rnd.randint(0, W - L); y = 0 if side == "t" else H - depth
            d.rectangle((x, y, x + L, y + depth), fill=(236, 236, 232))
        else:
            y = rnd.randint(0, H - L); x = 0 if side == "l" else W - depth
            d.rectangle((x, y, x + depth, y + L), fill=(236, 236, 232))
    return im


def chip_corners(card, amount, seed):
    rnd = random.Random(seed)
    im = card.convert('RGB')
    d = ImageDraw.Draw(im)
    for cx, cy in [(0, 0), (W, 0), (0, H), (W, H)]:
        if rnd.random() < 0.5 + 0.5 * amount:
            r = int(10 + 38 * amount * rnd.uniform(0.6, 1))
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(238, 238, 234))
    return im


def scratch(card, amount, seed):
    rnd = random.Random(seed)
    im = card.convert('RGB')
    d = ImageDraw.Draw(im, "RGBA")
    for _ in range(int(14 * amount)):
        x, y = rnd.randint(40, W - 40), rnd.randint(40, H - 40)
        dx, dy = rnd.randint(-160, 160), rnd.randint(-160, 160)
        d.line((x, y, x + dx, y + dy), fill=(255, 255, 255, rnd.randint(70, 150)), width=rnd.choice([1, 1, 2]))
    return im


def shot(card, seed, level=1, size=None):
    """A fake phone shot of the card (no sleeve). size = (w, h) of the photo, default 900 x 1200."""
    return augment.make_shot(card, seed, level, sleeve=False)


def _plain_bg(rnd):
    """A plain table: one colour with a soft light fall-off and a little noise (what we ask the user to use)."""
    base = rnd.choice([(30, 30, 34), (50, 40, 32), (24, 52, 44), (28, 38, 70), (70, 70, 74), (20, 20, 20), (96, 74, 52)])
    a = np.zeros((augment.PHOTO_H, augment.PHOTO_W, 3), dtype=np.float32) + np.array(base, dtype=np.float32)
    yy, xx = np.mgrid[:augment.PHOTO_H, :augment.PHOTO_W]
    fall = 1.0 - 0.25 * (((xx - augment.PHOTO_W * rnd.uniform(0.3, 0.7)) / augment.PHOTO_W) ** 2 + ((yy - augment.PHOTO_H * 0.4) / augment.PHOTO_H) ** 2)
    a = a * fall[..., None] + np.random.RandomState(rnd.randint(0, 9999)).normal(0, 2.5, a.shape)
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def plain_shot(card, seed, level=1):
    """A fake phone shot on a plain table (same tilt, glare, blur, JPEG as `shot`)."""
    old = augment.background
    augment.background = _plain_bg
    try:
        return augment.make_shot(card, seed, level, sleeve=False)
    finally:
        augment.background = old
