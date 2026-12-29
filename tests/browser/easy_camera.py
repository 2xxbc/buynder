"""Easy camera (feature/easy-camera) with a canvas as the fake camera: the outline turns green with "Full card in view" only when all four sides are
seen (never for a cut-off card, a card that is too close, or an empty table), otherwise one plain tip; the shutter is never blocked; on the shutter the
sharpest of a few frames is the one sent. 360, 390 and desktop. Screenshots in ~/buynder-screens/easy-camera.
Run (dev server for the branch on :5199):  python tests/browser/easy_camera.py [--site http://localhost:5199]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default=os.path.expanduser("~/buynder-screens/easy-camera"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFilter

W, H = 1280, 960
TMP = tempfile.mkdtemp(prefix="easycam-")


def scene_file(name, scale=1.0, dx=0.0, dy=0.0, none=False, blur=0):
    """A card (yellow border, busy art, text lines) at the outline's place times `scale`, moved by (dx, dy) of the frame, on a grey table, as a looping y4m video
    for Chromium's fake camera (made with ffmpeg)."""
    path = os.path.join(TMP, name + ".y4m")
    if os.path.exists(path):
        return path
    img = Image.new("RGB", (W, H), (88, 86, 84))
    if not none:
        bh = 0.8 * H
        bw = bh * 63 / 88
        w, h = bw * scale, bh * scale
        x, y = W / 2 + dx * W - w / 2, H / 2 + dy * H - h / 2
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((x, y, x + w, y + h), radius=w * 0.05, fill=(232, 204, 60))
        m = w * 0.07
        d.rectangle((x + m, y + m, x + w - m, y + m + h * 0.55), fill=(40, 90, 160))
        for i in range(160):
            d.rectangle((x + m + ((i * 53) % 97) / 100 * (w - 2 * m - 20), y + m + ((i * 29) % 89) / 100 * (h * 0.55 - 20),) * 1 + (x + m + ((i * 53) % 97) / 100 * (w - 2 * m - 20) + 18, y + m + ((i * 29) % 89) / 100 * (h * 0.55 - 20) + 18),
                        fill=((i * 47) % 255, (i * 91) % 255, (i * 13) % 255))
        d.rectangle((x + m, y + h * 0.66, x + w - m, y + h * 0.92), fill=(250, 246, 230))
        for i in range(26):
            d.rectangle((x + m + 8, y + h * 0.67 + i * 14, x + m + 8 + (w - 2 * m - 16) * (0.4 + ((i * 37) % 60) / 100), y + h * 0.67 + i * 14 + 3), fill=(60, 60, 60))
        img = img.filter(ImageFilter.GaussianBlur(0.7 + blur))
    png = os.path.join(TMP, name + ".png")
    img.save(png)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-framerate", "10", "-i", png, "-t", "3", "-pix_fmt", "yuv420p", path], check=True)
    return path


def start(pw, width, video):
    browser = pw.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", f"--use-file-for-fake-video-capture={video}"])
    ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce", permissions=["camera"])
    page = ctx.new_page()
    api = FakeApi(logged_in=True)
    posts = []
    page.on("request", lambda r: posts.append(r) if "/grade-photo" in r.url and r.method == "POST" else None)
    api.handlers.append(("POST", r"/grade-photo", lambda a, b: (200, {"ok": False, "side": "front", "problems": [{"code": "blurry", "text": "x"}]})))
    page.route(f"{API_ORIGIN}/**", api.handle)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(args.site + "/scanner?mode=grade")
    page.wait_for_selector("text=front of the card")
    page.get_by_test_id("open-camera").click()
    page.wait_for_selector("[data-testid=outline]")
    return browser, page, posts, errors


def state(page, wait=1900):
    page.wait_for_timeout(wait)
    return page.get_by_test_id("guided-camera").get_attribute("data-in-view"), page.get_by_test_id("camera-help").inner_text(), page.get_by_test_id("camera-advice").inner_text()


SCENES = [("cut at the top", dict(dy=-0.16)), ("cut at the left", dict(dx=-0.2)), ("cut at the bottom", dict(dy=0.16)), ("cut at a corner", dict(dx=0.12, dy=0.1)),
          ("much too close", dict(scale=1.6)), ("far away", dict(scale=0.55)), ("no card", dict(none=True))]


def run(width):
    n = str(width)
    with sync_playwright() as pw:
        browser, page, posts, errors = start(pw, width, scene_file("exact"))
        green, help_text, tip = state(page)
        ok(green == "yes" and "Full card in view" in help_text, f"[{n}] a card lined up with the outline: green and 'Full card in view' ({green}, {help_text!r}, {tip!r})")
        ok("rgb(111,211,154)" in page.locator("[data-testid=outline] rect").first.get_attribute("stroke"), f"[{n}] the outline itself is green")
        page.screenshot(path=f"{args.out}/green-{n}.png")
        browser.close()
        for name, kw in (SCENES if width != 390 else SCENES[:1] + SCENES[-1:]):
            browser, page, posts, errors = start(pw, width, scene_file(name.replace(" ", "_"), **kw))
            green, help_text, tip = state(page)
            ok(green == "no" and "Full card" not in help_text, f"[{n}] {name}: not green")
            ok(bool(tip.strip()), f"[{n}] {name}: one plain tip ({tip!r})")
            if name == "cut at the top":
                page.screenshot(path=f"{args.out}/cut-top-{n}.png")
                shutter = page.locator("[data-shutter]")
                ok(shutter.is_enabled(), f"[{n}] the shutter is never blocked, even when the card is cut off")
                shutter.click()
                page.wait_for_timeout(1500)
                ok(len(posts) == 1, f"[{n}] a photo is still taken and sent from a cut-off view ({len(posts)})")
            ok(not errors, f"[{n}] {name}: no page errors {errors}")
            browser.close()


def sharpest():
    with sync_playwright() as pw:
        browser, page, posts, errors = start(pw, 390, scene_file("exact"))
        out = page.evaluate("""async () => {
          const cam = await import('/src/components/camera.js')
          const inview = await import('/src/components/cardInView.js')
          const c = document.createElement('canvas'); c.width = 960; c.height = 720
          Object.defineProperty(c, 'videoWidth', { get: () => c.width }); Object.defineProperty(c, 'videoHeight', { get: () => c.height })
          const ctx = c.getContext('2d')
          const levels = [5, 0, 3, 8]; let k = 0
          const paint = () => { ctx.filter = 'none'; ctx.fillStyle = 'rgb(90,90,90)'; ctx.fillRect(0, 0, 960, 720); ctx.filter = `blur(${levels[k % 4]}px)`
            for (let i = 0; i < 40; i++) { ctx.fillStyle = i % 2 ? 'white' : 'black'; ctx.fillRect(300 + i * 8, 200, 4, 300) } }
          paint()
          const t = setInterval(() => { k++; paint() }, 100)
          const real = ctx.drawImage.bind(ctx)
          const { blob, scores } = await cam.captureSharpest(c, { x: 0.3, y: 0.2, w: 0.4, h: 0.5 }, { frames: 4, gapMs: 100 })
          clearInterval(t)
          const bmp = await createImageBitmap(blob)
          const s = document.createElement('canvas'); s.width = 320; s.height = Math.round(320 * 360 / 384)
          const sx = s.getContext('2d', { willReadFrequently: true }); sx.drawImage(bmp, 960 * 0.3, 720 * 0.2, 960 * 0.4, 720 * 0.5, 0, 0, s.width, s.height)
          const px = sx.getImageData(0, 0, s.width, s.height).data; const g = new Uint8Array(s.width * s.height)
          for (let i = 0; i < g.length; i++) g[i] = (px[i * 4] + px[i * 4 + 1] + px[i * 4 + 2]) / 3
          return { scores, sent: inview.sharpness(g, s.width, s.height) }
        }""")
        scores, sent = out["scores"], out["sent"]
        ok(len(scores) == 4 and max(scores) > 2 * min(scores), f"[sharpest] four frames with clearly different sharpness {scores}")
        ok(sent >= 0.6 * max(scores), f"[sharpest] the frame that was kept is the sharpest one (kept {round(sent)}, scores {scores})")
        browser.close()


for w in (360, 390, 1280):
    run(w)
sharpest()
print("ALL PASSED" if not fails else f"FAILED {len(fails)}")
sys.exit(1 if fails else 0)
