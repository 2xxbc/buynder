"""Retake screen (feature/easy-camera): one clear reason, the corners the picture cut off ringed on the person's photo, no carry-on for a cut-off card,
carry-on for a blurry one (sent again with lenient=1) with the result page saying so. 360, 390, desktop. Dev server for the branch on :5199."""
import argparse
import io
import os
import sys

from PIL import Image
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default=os.path.expanduser("~/buynder-screens/easy-camera"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)


buf = io.BytesIO()
Image.new("RGB", (640, 480), (90, 90, 90)).save(buf, "JPEG")
JPG = buf.getvalue()
MEASURE = {"centering": {"lr": [50, 50], "tb": [50, 50], "widths": {}}, "edges": {}, "corners": {}, "surface": {"share": 0, "area": 1, "spots": []}}
sent = [False]


def gate(route, request):
    import json as _j
    sent.append(b'name="lenient"' in (request.post_data_buffer or b""))
    status, data = pick(sent[-1])
    route.fulfill(status=status, content_type="application/json", body=_j.dumps(data), headers={"Access-Control-Allow-Origin": request.headers.get("origin", "*"), "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "POST, OPTIONS"})


def pick(lenient):
    if lenient:
        return 200, {"ok": True, "side": "front", "problems": [], "soft": [{"code": "blurry", "text": "This photo is blurry."}], "measure": MEASURE}
    mode = MODE[0]
    if mode == "cut":
        return 200, {"ok": False, "side": "front", "problems": [{"code": "corners_cut", "text": "The card is cut off by the edge of the picture (at the top left, top right). Move back a little."},
                                                              {"code": "tilted", "text": "The card looks tilted."}],
                     "outline": [[-0.02, -0.05], [1.02, -0.05], [0.98, 0.9], [0.02, 0.9]], "unseen": ["top left", "top right"]}
    return 200, {"ok": False, "side": "front", "problems": [{"code": "blurry", "text": "This photo is blurry. Hold still, tap the card to focus and retake it."}],
                 "outline": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]]}


MODE = ["cut"]
with sync_playwright() as pw:
    for width in (360, 390, 1280):
        n = str(width)
        browser = pw.chromium.launch()
        page = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.route(f"{API_ORIGIN}/grade-photo", lambda route, request: route.fulfill(status=200, headers={"Access-Control-Allow-Origin": request.headers.get("origin", "*"), "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "POST, OPTIONS"}) if request.method == "OPTIONS" else gate(route, request))
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        sent[:] = [False]
        MODE[0] = "cut"
        page.goto(args.site + "/scanner?mode=grade")
        page.wait_for_selector("text=front of the card")
        page.locator("input[type=file]").set_input_files({"name": "p.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("[data-testid=retake-reason]")
        reason = page.get_by_test_id("retake-reason").inner_text()
        ok("top left" in reason and "top right" in reason, f"[{n}] one clear reason that names the cut-off corners ({reason!r})")
        ok(page.get_by_test_id("retake-reason").count() == 1 and "1 more thing" in page.content(), f"[{n}] only one reason shown, the rest counted")
        ok(page.get_by_test_id("unseen-corner").count() == 2, f"[{n}] two corners ringed on the photo")
        ok(page.get_by_test_id("carry-on").count() == 0, f"[{n}] a cut-off card cannot be carried on")
        page.screenshot(path=f"{args.out}/retake-cut-{n}.png")
        MODE[0] = "blur"
        page.locator("input[type=file]").set_input_files({"name": "p.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("[data-testid=carry-on]")
        ok(page.get_by_test_id("unseen-corner").count() == 0, f"[{n}] no corner rings for a blurry photo")
        page.screenshot(path=f"{args.out}/retake-blur-{n}.png")
        page.get_by_role("button", name="Carry on with this photo").click()
        page.wait_for_selector("[data-testid=carried-on]")
        ok(sent[-1] is True and sent[1] is False, f"[{n}] carried on: sent again with lenient=1 ({sent})")
        ok("blurry" in page.get_by_test_id("carried-on").inner_text(), f"[{n}] the page says the photo was carried on")
        ok(not errors, f"[{n}] no page errors {errors}")
        browser.close()
    # The reason and the Retake button must both be on the FIRST screen of a phone, not under the bottom pill
    for w, h in ((360, 740), (390, 844)):
        browser = pw.chromium.launch()
        page = browser.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.route(f"{API_ORIGIN}/grade-photo", lambda route, request: route.fulfill(status=200, headers={"Access-Control-Allow-Origin": request.headers.get("origin", "*"), "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "POST, OPTIONS"}) if request.method == "OPTIONS" else gate(route, request))
        MODE[0] = "cut"
        sent[:] = [False]
        page.goto(args.site + "/scanner?mode=grade")
        page.wait_for_selector("text=front of the card")
        page.locator("input[type=file]").set_input_files({"name": "p.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("[data-testid=retake-reason]")
        page.wait_for_timeout(400)
        pill = page.locator("nav.fixed, nav[aria-label='Main'], nav:has(a[href='/scanner'])").last
        pill_top = pill.bounding_box()["y"] if pill.count() and pill.is_visible() and pill.bounding_box()["y"] > h / 2 else h
        for what, loc in (("the reason", page.get_by_test_id("retake-reason")), ("the Retake button", page.get_by_test_id("open-camera")), ("the Choose another photo button", page.get_by_text("Choose another front photo")),
                          ("the photo with its rings", page.get_by_test_id("unseen-corner").first)):
            bb = loc.bounding_box()
            ok(bb is not None and bb["y"] >= 0 and bb["y"] + bb["height"] <= pill_top - 2, f"[{w}x{h}] {what} is inside the first screen, above the bottom pill ({None if bb is None else round(bb['y'] + bb['height'])} <= {round(pill_top)})")
        ok(page.evaluate("document.activeElement.dataset.testid") == "retake-box", f"[{w}x{h}] focus is on the reason box")
        ok(page.get_by_test_id("retake-box").bounding_box()["y"] < page.get_by_test_id("open-camera").bounding_box()["y"], f"[{w}x{h}] the reason is above the buttons")
        page.screenshot(path=f"{args.out}/retake-first-screen-{w}.png")
        browser.close()
    # The outline and the rings are drawn ON the photo: the svg box equals the picture box, and every ring centre is on or inside the picture's edge
    def jpeg(w, h):
        b = io.BytesIO()
        Image.new("RGB", (w, h), (90, 90, 90)).save(b, "JPEG")
        return b.getvalue()
    close = lambda a, b: all(abs(a[k] - b[k]) <= 1 for k in ("x", "y", "width", "height"))  # noqa: E731
    for shape, (iw, ih) in (("wide", (900, 520)), ("tall", (520, 900))):
        for w, h in ((360, 740), (390, 844), (1280, 900)):
            for mode in ("cut", "blur"):
                browser = pw.chromium.launch()
                page = browser.new_context(viewport={"width": w, "height": h}, reduced_motion="reduce").new_page()
                api = FakeApi(logged_in=True)
                page.route(f"{API_ORIGIN}/**", api.handle)
                page.route(f"{API_ORIGIN}/grade-photo", lambda route, request: route.fulfill(status=200, headers={"Access-Control-Allow-Origin": request.headers.get("origin", "*"), "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "POST, OPTIONS"}) if request.method == "OPTIONS" else gate(route, request))
                MODE[0] = mode
                sent[:] = [False]
                page.goto(args.site + "/scanner?mode=grade")
                page.wait_for_selector("text=front of the card")
                page.locator("input[type=file]").set_input_files({"name": "p.jpg", "mimeType": "image/jpeg", "buffer": jpeg(iw, ih)})
                page.wait_for_selector("[data-testid=retake-reason]")
                page.wait_for_timeout(300)
                tag = f"[{shape} {w}x{h} {mode}]"
                img = page.locator("[data-testid=photo-wrap] img").bounding_box()
                ok(close(page.locator("[data-testid=photo-wrap]").bounding_box(), img), f"{tag} the wrapper is exactly the picture")
                ok(close(page.locator("[data-testid=photo-wrap] svg").bounding_box(), img), f"{tag} the outline svg box equals the picture box")
                rings = page.get_by_test_id("unseen-corner")
                ok((rings.count() == 2) == (mode == "cut"), f"{tag} rings only for a cut-off card ({rings.count()})")
                for i in range(rings.count()):
                    r = rings.nth(i).bounding_box()
                    cx, cy = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
                    ok(img["x"] - 1 <= cx <= img["x"] + img["width"] + 1 and img["y"] - 1 <= cy <= img["y"] + img["height"] + 1, f"{tag} ring {i} centre is on or inside the picture edge")
                if mode == "cut":
                    ok(page.get_by_test_id("unseen-note").bounding_box()["y"] >= img["y"] + img["height"] - 1, f"{tag} the note sits below the picture, outside the wrapper")
                    if w == 360:
                        ok(img["height"] > 100, f"{tag} with no Carry on box the photo is taller than 96 px ({round(img['height'])})")
                if mode == "blur":
                    page.get_by_role("button", name="Carry on with this photo").click()
                    page.wait_for_selector("[data-testid=carried-on]")
                    ok(close(page.locator("[data-testid=photo-wrap]").bounding_box(), page.locator("[data-testid=photo-wrap] img").bounding_box()), f"{tag} carried-on view: the wrapper is exactly the picture")
                browser.close()
print("ALL PASSED" if not fails else f"FAILED {len(fails)}")
sys.exit(1 if fails else 0)
