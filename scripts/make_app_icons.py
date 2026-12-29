"""Make the home-screen app icons from our logo (frontend/public/websiteiconlogo.png: the olive "B" pill).
Needs Pillow only. Writes square PNGs on the solid page colour (#1B1719), because iOS fills transparent icons with black
and Android crops "maskable" icons to a circle or squircle:
  apple-touch-icon.png  180 x 180, pill about 74% of the square
  icon-192.png / icon-512.png  "any" purpose, pill about 74%
  icon-maskable-512.png  pill about 56%, so a circular crop (the safe zone is the middle 80%) never cuts it
Run:  ~/pokemarket/venv/bin/python scripts/make_app_icons.py
"""
import os
from PIL import Image

PUBLIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "public")
BG = (0x1B, 0x17, 0x19, 255)
logo = Image.open(os.path.join(PUBLIC, "websiteiconlogo.png")).convert("RGBA")
logo = logo.crop(logo.getbbox())          # trim the empty border so the pill's size is exact


def icon(size, share, name):
    canvas = Image.new("RGBA", (size, size), BG)
    scale = size * share / max(logo.size)
    pill = logo.resize((round(logo.width * scale), round(logo.height * scale)), Image.LANCZOS)
    canvas.alpha_composite(pill, ((size - pill.width) // 2, (size - pill.height) // 2))
    canvas.convert("RGB").save(os.path.join(PUBLIC, name), optimize=True)
    print("wrote", name, size)


icon(180, 0.74, "apple-touch-icon.png")
icon(192, 0.74, "icon-192.png")
icon(512, 0.74, "icon-512.png")
icon(512, 0.56, "icon-maskable-512.png")
