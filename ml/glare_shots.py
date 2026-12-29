"""Synthetic glare for testing: soft white blobs + a diagonal sheen band, like a phone flash on a sleeved/holo card."""
import random
from PIL import Image, ImageDraw, ImageFilter, ImageChops

def add_glare(im, level="heavy", seed=0):
    rnd = random.Random(seed)
    w, h = im.size
    mask = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(mask)
    blobs = {"mild": 1, "heavy": 2}[level]
    peak = {"mild": 200, "heavy": 255}[level]
    for _ in range(blobs):
        cx, cy = rnd.uniform(.25, .75) * w, rnd.uniform(.25, .75) * h
        rx, ry = rnd.uniform(.12, .22) * w * (1.6 if level == "heavy" else 1), rnd.uniform(.08, .16) * h * (1.6 if level == "heavy" else 1)
        d.ellipse((cx - rx, cy - ry, cx + rx, cy + ry), fill=peak)
    if level == "heavy":                       # diagonal sheen across the card
        x0 = rnd.uniform(.2, .6) * w
        d.polygon([(x0, 0), (x0 + .18 * w, 0), (x0 + .18 * w - .35 * w, h), (x0 - .35 * w, h)], fill=150)
    mask = mask.filter(ImageFilter.GaussianBlur(max(w, h) * 0.035))
    white = Image.new("RGB", (w, h), (255, 255, 255))
    return Image.composite(white, im, mask)
