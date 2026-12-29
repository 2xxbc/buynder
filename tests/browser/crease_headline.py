"""Grade check result with a SUSPECTED crease: no single grade as the headline, a plain notice with the grade with and without a crease; a normal result still
shows its grade. Fake API, 360 / 390 px and desktop.
Run (dev server for the branch on :5199):  python tests/browser/crease_headline.py [--site http://localhost:5199]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default=os.path.expanduser("~/buynder-screens/crease"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
JPG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbfcffd9")
PIC = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
QUAD = [[0.2, 0.1], [0.8, 0.1], [0.8, 0.9], [0.2, 0.9]]
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def gate(side):
    return {"ok": True, "side": side, "problems": [], "annotated": PIC, "quad": QUAD,
            "measure": {"centering": {"lr": [50, 50], "tb": [50, 50], "widths": {}}, "edges": {}, "corners": {}, "surface": {"share": 0.0}},
            "editor": {"image": PIC, "size": [710, 960], "outer": {"left": 40, "top": 40, "right": 670, "bottom": 920},
                       "inner": {"left": 62, "top": 64, "right": 648, "bottom": 896}, "measured": True}}


def result(crease):
    return {"ok": True, "grade": 6, "range": [1, 9], "confidence": "low", "condition": "LP", "crease": crease,
            "subscores": {k: {"score": 6, "text": "x"} for k in ("centering", "corners", "edges", "surface")},
            "limits": "Cannot see creases.", "asks": ["Many thin light lines show on the back."], "disclaimer": "Estimated grade, not an official grade. We are not affiliated with PSA."}


def run(width, name, crease):
    with sync_playwright() as pw:
        page = pw.chromium.launch().new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        api.handlers.append(("POST", r"/grade-photo", lambda _a, _b: (200, gate("front"))))
        api.handlers.append(("POST", r"/grade-check", lambda _a, _b: (200, {"ok": True, "front": gate("front"), "back": gate("back"), "result": result(crease)})))
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.goto(args.site + "/scanner?mode=grade")
        page.wait_for_selector("text=front of the card")
        fi = page.locator("input[type=file]")
        fi.set_input_files({"name": "f.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The front photo looks good.")
        page.get_by_role("button", name="Next: photo of the back").click()
        page.wait_for_selector("text=back of the card")
        fi.set_input_files({"name": "b.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The back photo looks good.")
        page.get_by_role("button", name="Get the estimated grade").click()
        page.wait_for_selector("text=Grade check result")
        head = page.get_by_test_id("crease-headline")
        if crease:
            ok(head.count() == 1, f"[{name}] a possible crease replaces the single grade")
            text = head.inner_text()
            ok("cannot be trusted" in text, f"[{name}] says the grade cannot be trusted")
            ok("No crease:" in text and "about 6/10" in text and "likely 5 to 7" in text, f"[{name}] shows the grade without a crease")
            ok("long crease" in text and "about 2/10 or lower" in text, f"[{name}] shows the grade with a crease")
            ok(page.get_by_label("Estimated grade 6 out of 10").count() == 0, f"[{name}] no big single grade is shown")
            ok(page.locator("text=looks like").count() == 0, f"[{name}] no condition headline is shown")
        else:
            ok(head.count() == 0, f"[{name}] a normal result has no crease headline")
            ok(page.get_by_label("Estimated grade 6 out of 10").count() == 1, f"[{name}] a normal result shows its grade")
        overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        ok(overflow <= 0, f"[{name}] no sideways scroll ({overflow} px)")
        page.screenshot(path=os.path.join(args.out, f"{name}-{'crease' if crease else 'plain'}.png"), full_page=False)


for w, n in ((360, "360"), (390, "390"), (1280, "desktop")):
    run(w, n, {"suspected": True, "without": 6, "range_without": [5, 7], "with": 2})
    run(w, n, None)
print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
sys.exit(1 if fails else 0)
