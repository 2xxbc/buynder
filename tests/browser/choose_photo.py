"""Choose a photo: the button must let a phone pick a SAVED photo (no capture attribute, which makes an iPhone open only the camera).
At 390 px and 360 px: front then back accept a saved photo; the Price scan's upload button has no capture either.
Run (dev server for the branch on :5199):  ~/pw/bin/python tests/browser/choose_photo.py [--site http://localhost:5199]
"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/grade-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
JPG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbfcffd9")
ANNOT = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
GOOD = {"ok": True, "side": "front", "problems": [], "annotated": ANNOT}
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def answers(*items):
    queue = list(items)
    return lambda _api, _body: queue.pop(0) if queue else (500, {"error": "unexpected call"})


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (390, 360):
        page = browser.new_context(viewport={"width": width, "height": 844}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        api.handlers.append(("POST", r"/grade-photo", answers((200, GOOD), (200, {**GOOD, "side": "back"}))))
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.goto(args.site + "/scanner?mode=grade")
        page.wait_for_selector("text=front of the card")
        fi = page.locator("input[type=file]")
        ok(fi.count() == 1, f"[{width}] one photo input on the grade page")
        ok(fi.get_attribute("capture") is None, f"[{width}] the grade input has no capture attribute (phone offers library, camera and files)")
        ok("image" in (fi.get_attribute("accept") or ""), f"[{width}] it accepts images")
        ok(page.get_by_text("Choose a photo", exact=True).is_visible(), f"[{width}] the button says Choose a photo")
        fi.set_input_files({"name": "IMG_0001.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The front photo looks good.")
        ok(True, f"[{width}] a saved front photo is accepted")
        page.get_by_role("button", name="Next: photo of the back").click()
        page.wait_for_selector("text=back of the card")
        ok(page.locator("input[type=file]").get_attribute("capture") is None, f"[{width}] still no capture on the back step")
        page.locator("input[type=file]").set_input_files({"name": "IMG_0002.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The back photo looks good.")
        ok(True, f"[{width}] a saved back photo is accepted")
        page.goto(args.site + "/scanner")
        page.wait_for_selector("h1")
        price = page.locator("input[type=file]")
        ok(price.count() == 0 or price.first.get_attribute("capture") is None, f"[{width}] the Price scan's upload has no capture either")
    browser.close()
print("FAILED" if fails else "ALL PASSED", len(fails))
sys.exit(1 if fails else 0)
