"""Scanner end to end with a FAKE camera (Chromium's built-in test video) and the fake API.
Covers: camera starts, preview + guide box, snap, upload to /scan-card, matches with images/prices, add to
collection (two-step save), watchlist, upload-a-photo fallback, permission denied, no camera, and plain http.
Run (dev server for the branch on :5199, from the repo root):  ~/pw/bin/python tests/browser/scanner_flow.py [--site http://localhost:5199]
"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/scanner-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
CARDS = fixture("new-set")["cards"][:3]
ROWS = [{"poketrace_id": c["poketrace_id"], "name": c["name"], "set_name": c["set_name"], "number": "173/167",
         "image": c["image_url"], "display_price": c["price"]} for c in CARDS]
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def scan_handler(api, body):
    api.scans = getattr(api, "scans", 0) + 1
    return 200, {"detected_name": CARDS[0]["name"], "detected_number": "173/167", "matches": ROWS}


def new_page(browser, api, **ctx_args):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce", **ctx_args)
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return ctx, page, errors


with sync_playwright() as pw:
    # --- 1. a working (fake) camera
    browser = pw.chromium.launch(args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
    api = FakeApi(logged_in=True)
    api.handlers.append(("POST", r"/scan-card", scan_handler))
    ctx, page, errors = new_page(browser, api, permissions=["camera"])
    page.goto(args.site + "/scanner")
    page.get_by_role("button", name="Use camera").click()
    page.wait_for_selector("video", timeout=10000)
    page.wait_for_function("document.querySelector('video').videoWidth > 0", timeout=10000)
    ok(True, "camera preview starts")
    page.wait_for_timeout(1000)
    page.screenshot(path=f"{args.out}/camera-390.png")
    page.get_by_role("button", name="Take photo").or_(page.get_by_role("button", name="Snap")).first.click()
    page.wait_for_selector("text=/Matches|Which one is yours/", timeout=10000)
    ok(getattr(api, "scans", 0) == 1, "snap uploads one photo to /scan-card")
    ok(page.locator("li img").count() >= 3, "matches show card images")
    page.screenshot(path=f"{args.out}/matches-390.png")
    page.get_by_role("button", name="Add to collection").first.click()
    page.get_by_role("dialog").get_by_role("button", name="Add", exact=True).click()
    page.wait_for_selector("text=Added to your collection", timeout=5000)
    order = [p for (m, p) in api.calls if p.startswith("/save-card-poketrace") or p.startswith("/add-to-collection")]
    ok(len(order) == 2 and order[0].startswith("/save-card") and order[1].startswith("/add-to"), "save then add (two steps)")
    page.get_by_role("button", name="Add to watchlist").nth(1).click()
    page.wait_for_selector("text=/on your watchlist|Added to your watchlist/", timeout=5000)
    ok(True, "add to watchlist works")
    ok(not errors, f"no page errors {errors}")
    ctx.close()

    # --- 2. upload-a-photo fallback (no camera needed)
    ctx, page, errors = new_page(browser, api)
    page.goto(args.site + "/scanner")
    page.locator("input[type=file]").set_input_files({"name": "card.png", "mimeType": "image/png", "buffer": PNG})
    page.wait_for_selector("text=/Matches|Which one is yours/", timeout=10000)
    ok(True, "upload-a-photo fallback finds matches")
    ctx.close()

    # --- 2a. a blurry photo: a clear "retake" message, no matches
    api3 = FakeApi(logged_in=True)
    api3.handlers.append(("POST", r"/scan-card", lambda a, b: (200, {
        "error": "This photo is too blurry, please retake it (hold the card still and let the camera focus).", "blurry": True})))
    ctx, page, errors = new_page(browser, api3)
    page.goto(args.site + "/scanner")
    page.locator("input[type=file]").set_input_files({"name": "blur.png", "mimeType": "image/png", "buffer": PNG})
    page.wait_for_selector("text=too blurry", timeout=10000)
    ok(page.locator("text=Which one is yours").count() == 0, "blurry photo: asks for a retake, shows no matches")
    ctx.close()

    # --- 2b. a graded slab: the label's grade is shown and passed to the card page; an unread grade is not guessed
    for label, slab, want in (
        ("read", {"company": "PSA", "grade": "10", "grade_key": "PSA_10", "cert": "61234567", "year": "2023", "sure": True}, True),
        ("unread", {"company": "PSA", "grade": None, "grade_key": None, "cert": None, "year": None, "sure": False}, False),
    ):
        api2 = FakeApi(logged_in=True)
        api2.handlers.append(("POST", r"/scan-card", lambda a, b, slab=slab: (200, {
            "detected_name": CARDS[0]["name"], "detected_number": "173/167", "matches": ROWS, "slab": slab})))
        ctx, page, errors = new_page(browser, api2)
        page.goto(args.site + "/scanner")
        page.locator("input[type=file]").set_input_files({"name": "slab.png", "mimeType": "image/png", "buffer": PNG})
        page.wait_for_selector("text=/Matches|Which one is yours/", timeout=10000)
        body = page.inner_text("main")
        href = page.locator("li a").first.get_attribute("href") or ""
        if want:
            ok("PSA 10" in body and "61234567" in body, "slab: grade and cert shown")
            ok(href.endswith("?grade=PSA_10"), f"slab: card link carries the grade ({href[-20:]})")
        else:
            ok("couldn't read the grade" in body, "slab: unread grade says so")
            ok("grade=" not in href, "slab: no grade guessed in the link")
        page.screenshot(path=f"{args.out}/slab-{label}-390.png")
        ok(not errors, f"slab {label}: no page errors")
        ctx.close()

    # --- 2c. the "We read" box and the "not sure" warning follow the combined result, not the raw OCR
    for label, extra, want_read, want_unsure in (
        ("clear picture match, junk OCR", {"detected_name": None, "confident": False, "unsure": False, "how": "image"}, False, False),
        ("close call", {"detected_name": None, "confident": True, "unsure": True, "how": "image"}, False, True),
        ("name agrees with the cards", {"detected_name": CARDS[0]["name"], "confident": False, "unsure": False, "how": "image"}, True, False),
    ):
        api4 = FakeApi(logged_in=True)
        api4.handlers.append(("POST", r"/scan-card", lambda a, b, extra=extra: (200, {"detected_number": None, "matches": ROWS, **extra})))
        ctx, page, errors = new_page(browser, api4)
        page.goto(args.site + "/scanner")
        page.locator("input[type=file]").set_input_files({"name": "x.png", "mimeType": "image/png", "buffer": PNG})
        page.wait_for_selector("text=/Matches|Which one is yours/", timeout=10000)
        body = page.inner_text("main")
        ok(("We read" in body) == want_read, f"{label}: read-text box {'shown' if want_read else 'hidden'}")
        ok(("not sure" in body) == want_unsure, f"{label}: 'not sure' warning {'shown' if want_unsure else 'hidden'}")
        if not want_read:
            ok("Matched by picture" in body, f"{label}: says it was matched by picture")
        page.screenshot(path=f"{args.out}/readbox-{want_read}-{want_unsure}-390.png")
        ok(not errors, f"{label}: no page errors")
        ctx.close()

    # --- 2d. a PSA 10 slab: the PSA 10 price is the headline
    api5 = FakeApi(logged_in=True)
    api5.handlers.append(("POST", r"/scan-card", lambda a, b: (200, {
        "detected_name": CARDS[0]["name"], "detected_number": "116", "matches": ROWS, "how": "image", "unsure": False,
        "slab": {"company": "PSA", "grade": "10", "grade_key": "PSA_10", "cert": "164951311", "year": "2026", "sure": True}})))
    ctx, page, errors = new_page(browser, api5)
    page.goto(args.site + "/scanner")
    page.locator("input[type=file]").set_input_files({"name": "slab.png", "mimeType": "image/png", "buffer": PNG})
    page.wait_for_selector("text=PSA 10 price", timeout=10000)
    page.wait_for_selector("text=/\\$419/", timeout=10000)
    ok("eBay sales" in page.inner_text("main"), "PSA 10 slab: headline price from eBay graded sales shown")
    page.screenshot(path=f"{args.out}/slab-price-390.png")
    ok(not errors, "slab price: no page errors")
    ctx.close()
    # --- 2e. a sealed box: the answer is a list of products linking to their pages (phone and desktop)
    BOXES = [{"id": 7, "tcgplayer_id": "111", "name": "Astral Radiance Booster Box", "kind": "booster_box", "image_url": "https://img.test/b.png", "price": 150.0, "low_data": False, "score": 0.81},
             {"id": 8, "tcgplayer_id": "222", "name": "Astral Radiance Elite Trainer Box", "kind": "elite_trainer_box", "image_url": None, "price": None, "low_data": True, "score": 0.74}]
    for label, best, size in (("sealed best match", 7, (390, 844)), ("sealed unsure", None, (1280, 800))):
        api6 = FakeApi(logged_in=True)
        api6.handlers.append(("POST", r"/scan-card", lambda a, b, best=best: (200, {"sealed": {"matches": BOXES, "best": best, "how": "image"}})))
        ctx = browser.new_context(viewport={"width": size[0], "height": size[1]}, reduced_motion="reduce")
        page = ctx.new_page()
        page.route(f"{API_ORIGIN}/**", api6.handle)
        page.route("https://img.test/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.site + "/scanner")
        page.locator("input[type=file]").set_input_files({"name": "box.png", "mimeType": "image/png", "buffer": PNG})
        page.wait_for_selector("text=Astral Radiance Booster Box", timeout=10000)
        body = page.inner_text("main")
        ok("sealed product" in body, f"{label}: says it looks like a sealed product")
        ok(("Best match" in body) == (best is not None), f"{label}: 'Best match' only when the server is sure")
        ok("No price yet" in body and "$150" in body, f"{label}: price shown, 'No price yet' when unknown")
        ok(page.locator("a[href='/sealed/8']").count() == 1, f"{label}: each product links to its page")
        ok("Add to collection" not in body, f"{label}: no card buttons for a box")
        page.screenshot(path=f"{args.out}/sealed-{size[0]}.png")
        ok(not errors, f"{label}: no page errors")
        if size[0] == 1280:
            ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{label}: no sideways scroll")
        ctx.close()
    browser.close()

    # --- 3. permission denied: the real browser refuses the camera
    browser = pw.chromium.launch(args=["--use-fake-device-for-media-stream", "--deny-permission-prompts"])
    ctx, page, errors = new_page(browser, FakeApi(logged_in=True))
    page.add_init_script("navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('no', 'NotAllowedError'))")
    page.goto(args.site + "/scanner")
    page.get_by_role("button", name="Use camera").click()
    page.wait_for_timeout(1500)
    text = page.inner_text("main")
    ok("allow" in text.lower() or "blocked" in text.lower() or "permission" in text.lower(), "permission denied gives a clear message")
    ok(page.locator("input[type=file]").count() == 1, "upload fallback still offered after denial")
    page.screenshot(path=f"{args.out}/denied-390.png")
    ctx.close()
    browser.close()

    # --- 4. no camera at all
    browser = pw.chromium.launch()
    ctx, page, errors = new_page(browser, FakeApi(logged_in=True))
    page.add_init_script("navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException('none', 'NotFoundError'))")
    page.goto(args.site + "/scanner")
    page.get_by_role("button", name="Use camera").click()
    page.wait_for_timeout(1000)
    ok("camera" in page.inner_text("main").lower(), "no camera gives a clear message")
    ctx.close()
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
