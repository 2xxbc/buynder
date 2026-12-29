"""Fake phone shots of SEALED products (boxes, ETBs, bundles, tins) from their TCGplayer picture, to measure the scanner
without waiting for photos. Same idea as augment.make_shot for cards, with box shapes (the picture's own proportions,
no sleeve), shelf lines and plastic-wrap shine. `level` 1 (easy) .. 3 (hard)."""
import numpy as np
from PIL import Image

import augment


def autocrop(im, thresh=240, pad=0.02):
    """TCGplayer pictures sit on a white page; cut to the product so a 'photo' has no white frame around it."""
    rgb = im.convert("RGB")
    a = np.asarray(rgb)
    mask = (a < thresh).any(axis=2)
    if mask.sum() < 50:
        return rgb
    ys, xs = np.where(mask)
    x0, x1, y0, y1 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
    px, py = int((x1 - x0) * pad), int((y1 - y0) * pad)
    return rgb.crop((max(0, x0 - px), max(0, y0 - py), min(rgb.width, x1 + px), min(rgb.height, y1 + py)))


def make_box_shot(picture, seed, level=2):
    p = autocrop(picture)
    aspect = p.height / max(1, p.width)
    shine = {1: 0.0, 2: 0.25, 3: 0.5}[level] if seed % 2 == 0 else 0.0     # half the shots are wrapped
    return augment.make_shot(p, seed, level=level, aspect=aspect, sleeve=False, shine=shine, shelf=(seed % 3 == 0))
