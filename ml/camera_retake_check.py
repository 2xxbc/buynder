"""Retake flow on real owner cards pasted into camera frames: a card cut off at the top must come back as corners_cut naming the top corners (and can never be carried on);
a blurred one must come back as blurry, and with lenient=True be measured with a "soft" note. python camera_retake_check.py [--cards N]"""
import io
import os
import sys

from PIL import Image, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import camera_frames as cf  # noqa: E402
import grading as g  # noqa: E402

n = int(sys.argv[sys.argv.index("--cards") + 1]) if "--cards" in sys.argv else 6
B = cf.HOME + "owner-batch-1228/"
files = sorted(os.listdir(B), key=lambda f: int(f.split("_")[1]))
fw, fh = 1280, 960
for k in range(0, min(2 * n, len(files)), 2):
    card, table = cf.straighten(B + files[k])
    if card is None:
        continue
    for label, kw, blur in (("cut_top", dict(scale=1.0, dx=0, dy=-0.16, turn=0), 0), ("blur", dict(scale=1.0, dx=0, dy=0, turn=0), 9)):
        img = cf.frame(card, table, fw, fh, kw["scale"], kw["dx"], kw["dy"], kw["turn"], rgb=True)
        if blur:
            img = img.filter(ImageFilter.GaussianBlur(blur))
        b = io.BytesIO()
        img.save(b, "JPEG", quality=88)
        photo = Image.open(io.BytesIO(b.getvalue())).convert("RGB")
        bx, by, bw, bh = cf.guide_box(fw, fh)
        hint = [(bx, by), (bx + bw, by), (bx + bw, by + bh), (bx, by + bh)]
        r = g.analyze(photo, "front", level=True, hint=hint)
        l = g.analyze(photo, "front", level=True, hint=hint, lenient=True)
        print(f"card{k // 2 + 1:<3}{label:8} codes={[p['code'] for p in r.get('problems', [])]} unseen={r.get('unseen')} | lenient ok={l.get('ok')} soft={[p['code'] for p in l.get('soft', [])]} codes={[p['code'] for p in l.get('problems', [])]}", flush=True)
