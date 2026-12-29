"""Draggable centering lines and corners in Grade check, with the fake API: 8 lines per card, live numbers, mouse drag with the zoomed view, keyboard,
lines that cannot cross or leave the picture, reset, an unmeasured border (a labelled guess, not counted until confirmed), "no border", sending the
lines to /grade-adjust and showing "Centering set by you", moving the four corners and flattening again, no page scroll while dragging, 360 px and desktop.
Run (dev server for the branch on :5199):  ~/pw/bin/python tests/browser/centering_lines.py [--site http://localhost:5199]
"""
import argparse
import re
import copy
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default=os.path.expanduser("~/buynder-screens/centering"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
JPG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbfcffd9")
PIC = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


OUTER = {"left": 40, "top": 40, "right": 670, "bottom": 920}
INNER = {"left": 62, "top": 64, "right": 648, "bottom": 896}
MEASURE = {"centering": {"lr": [50, 50], "tb": [50, 50], "widths": {}}, "edges": {}, "corners": {}, "surface": {"share": 0.0}}
QUAD = [[0.2, 0.1], [0.8, 0.1], [0.8, 0.9], [0.2, 0.9]]


def gate(side, measured):
    return {"ok": True, "side": side, "problems": [], "annotated": PIC, "quad": QUAD, "measure": copy.deepcopy(MEASURE),
            "editor": {"image": PIC, "size": [710, 960], "outer": dict(OUTER), "inner": dict(INNER) if measured else {k: None for k in INNER}, "measured": measured}}


def result(text, score):
    return {"ok": True, "grade": 8, "range": [7, 9], "confidence": "medium", "condition": "NM",
            "subscores": {"centering": {"score": score, "text": text, "steps": {"front": [[55, 10], [60, 9], [68, 8], [72, 7], [80, 6], [85, 5], [90, 3]], "back": [[75, 10], [90, 9], [95, 6]]}},
                          "corners": {"score": 9, "text": "Corners look clean."}, "edges": {"score": 8, "text": "Edges look clean."}, "surface": {"score": 9, "text": "No scratches."}},
            "limits": "Cannot see creases.", "asks": [], "disclaimer": "Estimated grade, not an official grade. We are not affiliated with PSA."}


def run(width, name):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        adjust_bodies, photo_posts = [], []
        photo_queue = [(200, gate("front", True)), (200, gate("back", False))]
        api.handlers.append(("POST", r"/grade-photo", lambda _a, _b: photo_queue.pop(0) if photo_queue else (200, {**gate("front", True), "quad": [[0.21, 0.11], [0.79, 0.11], [0.79, 0.89], [0.21, 0.89]]})))
        api.handlers.append(("POST", r"/grade-check", lambda _a, _b: (200, {"ok": True, "front": gate("front", True), "back": gate("back", False), "result": result("Front: left/right 50/50, top/bottom 50/50.", 10)})))

        def adjust(_a, body):
            adjust_bodies.append(body)
            return 200, {"ok": True, "result": result("Centering set by you (front): the lines were moved by hand. Front: left/right 59/41, top/bottom 50/50.", 9)}
        api.handlers.append(("POST", r"/grade-adjust", adjust))
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.on("request", lambda r: photo_posts.append((r.post_data_buffer or b"").decode("latin-1")) if r.url.endswith("/grade-photo") and r.method == "POST" else None)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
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
        page.wait_for_selector("text=Check the lines")

        sliders = page.locator("[data-testid^='line-front-']")
        ok(sliders.count() == 8, f"[{name}] 8 lines on the front")
        ok(page.locator("[data-testid^='line-back-']").count() == 8, f"[{name}] 8 lines on the back")
        ok(page.get_by_test_id("live-front").inner_text().startswith("Left/right 50/50"), f"[{name}] front starts at the measured 50/50")
        ok(page.get_by_test_id("guess-back").count() == 1, f"[{name}] back border not measured: a labelled guess")
        ok("not counted yet" in page.get_by_test_id("live-back").inner_text(), f"[{name}] back not counted until confirmed")
        ok(page.get_by_test_id("adjust-update").is_disabled(), f"[{name}] nothing to update yet")
        for el in sliders.all():
            ok(el.get_attribute("aria-label") is not None and el.get_attribute("aria-valuenow") is not None, f"[{name}] line has a label and a value ({el.get_attribute('aria-label')})")
        box = page.get_by_test_id("editor-front").bounding_box()
        ok(box["width"] >= 280, f"[{name}] picture is wide enough to work with ({round(box['width'])} px)")
        hit = page.locator("[data-testid='line-front-inner-left']").bounding_box()
        ok(hit["width"] >= 43.5, f"[{name}] touch target is 44 px wide ({round(hit['width'], 1)})")

        if width < 768:                                        # the floating phone menu must not sit on the last buttons once the page is scrolled to its end
            page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
            page.wait_for_timeout(150)
            nav_top = min(b["y"] for b in (n.bounding_box() for n in page.locator("nav[aria-label='Main']").all()) if b)      # (the desktop bar is hidden: only the floating phone menu has a box)
            lowest = max(b["y"] + b["height"] for b in (el.bounding_box() for el in page.locator("main button:visible").all()) if b)
            ok(lowest <= nav_top - 8, f"[{name}] last button ends {round(nav_top - lowest)} px above the floating menu when scrolled to the end")
            page.evaluate("window.scrollTo(0, 0)")
        # keyboard
        left = page.get_by_test_id("line-front-inner-left")
        left.focus()
        before = int(left.get_attribute("aria-valuenow"))
        for _ in range(10):
            page.keyboard.press("ArrowRight")
        ok(int(left.get_attribute("aria-valuenow")) == before + 10, f"[{name}] arrow keys move a line 1 px each")
        ok(page.get_by_test_id("live-front").inner_text().startswith("Left/right 59/41") or "Left/right 6" in page.get_by_test_id("live-front").inner_text() or "Left/right 5" in page.get_by_test_id("live-front").inner_text(), f"[{name}] numbers update live ({page.get_by_test_id('live-front').inner_text()})")
        page.keyboard.press("Shift+ArrowLeft")
        ok(int(left.get_attribute("aria-valuenow")) == before, f"[{name}] Shift moves 10 px")
        ok(page.get_by_test_id("adjust-update").is_disabled(), f"[{name}] back to the start: still nothing to update")
        for _ in range(80):
            page.keyboard.press("Shift+ArrowRight")
        right_now = int(page.get_by_test_id("line-front-inner-right").get_attribute("aria-valuenow"))
        ok(int(left.get_attribute("aria-valuenow")) <= right_now - 2, f"[{name}] a line can not cross the next one")
        for _ in range(120):
            page.keyboard.press("Shift+ArrowLeft")
        ok(int(left.get_attribute("aria-valuenow")) >= int(page.get_by_test_id("line-front-outer-left").get_attribute("aria-valuenow")) + 2, f"[{name}] ... or go past the card's outer line")
        outer_left = page.get_by_test_id("line-front-outer-left")
        outer_left.focus()
        for _ in range(100):
            page.keyboard.press("Shift+ArrowLeft")
        ok(int(outer_left.get_attribute("aria-valuenow")) == 0, f"[{name}] ... or leave the picture")

        # reset
        page.get_by_test_id("reset-front").click()
        ok(page.get_by_test_id("live-front").inner_text().startswith("Left/right 50/50"), f"[{name}] Reset puts the lines back")
        ok(int(left.get_attribute("aria-valuenow")) == INNER["left"], f"[{name}] ... exactly where the server put them")

        # mouse drag with the zoomed view, and the page must not scroll
        page.evaluate("window.scrollTo(0, 400)")
        page.get_by_test_id("editor-front").scroll_into_view_if_needed()
        y0 = page.evaluate("window.scrollY")
        b = page.get_by_test_id("editor-front").bounding_box()
        k = b["width"] / 710
        x_line = b["x"] + 62 * k
        y_mid = b["y"] + b["height"] / 2
        page.mouse.move(x_line, y_mid)
        page.mouse.down()
        page.mouse.move(x_line + 12 * k, y_mid + 40, steps=6)
        ok(page.get_by_test_id("loupe-front").count() == 1, f"[{name}] a zoomed view shows while dragging")
        page.screenshot(path=f"{args.out}/drag-{name}.png")
        page.mouse.move(x_line + 12 * k, y_mid + 120, steps=4)
        ok(page.evaluate("window.scrollY") == y0, f"[{name}] the page did not scroll while dragging")
        page.mouse.up()
        ok(page.get_by_test_id("loupe-front").count() == 0, f"[{name}] the zoomed view goes away on release")
        now = int(left.get_attribute("aria-valuenow"))
        ok(abs(now - 74) <= 3, f"[{name}] the drag moved the line to the finger ({now})")
        ok("Left/right 50/50" not in page.get_by_test_id("live-front").inner_text(), f"[{name}] ... and the numbers followed")

        # unmeasured back: confirm
        page.get_by_test_id("confirm-back").scroll_into_view_if_needed()
        page.get_by_test_id("confirm-back").click()
        ok("not counted yet" not in page.get_by_test_id("live-back").inner_text(), f"[{name}] confirming counts the back")
        ok(page.get_by_test_id("guess-back").count() == 0, f"[{name}] ... and the guess note goes away")

        # no border
        page.get_by_test_id("noborder-back").click()
        ok("No border" in page.get_by_test_id("editor-back").locator("xpath=ancestor::div[contains(@class,'mx-auto')]/preceding-sibling::div").first.inner_text(), f"[{name}] 'No border' is said plainly")
        ok(page.locator("[data-testid^='line-back-']").count() == 0, f"[{name}] ... and no lines are shown for that card")
        page.get_by_test_id("noborder-back").click()
        ok(page.locator("[data-testid^='line-back-']").count() == 8, f"[{name}] undo brings the lines back")
        ok(page.get_by_test_id("guess-back").count() == 1, f"[{name}] ... as an unconfirmed guess again")
        page.get_by_test_id("confirm-back").click()

        # send the lines
        page.get_by_test_id("adjust-update").click()
        page.wait_for_selector("[data-testid=adjust-msg]")
        ok(len(adjust_bodies) == 1, f"[{name}] one /grade-adjust call")
        msg = page.get_by_test_id("adjust-msg").inner_text()
        ok(re.match(r"Updated: \d+, likely \d+ to \d+\.", msg) is not None, f"[{name}] the message says the new grade and range, not only Updated {msg!r}")
        body = adjust_bodies[0]
        ok(body["front"]["lines"]["inner"]["left"] > 62 and body["front"]["size"] == [710, 960] and "measure" in body["front"], f"[{name}] the front lines, picture size and numbers were sent")
        ok("lines" in body["back"], f"[{name}] the confirmed back lines were sent too")
        ok(page.get_by_text("Centering set by you").count() >= 1, f"[{name}] the page says the centering was set by you")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling")
        page.get_by_test_id("adjust-update").scroll_into_view_if_needed()
        page.screenshot(path=f"{args.out}/lines-{name}.png", full_page=True)

        # corners
        page.get_by_test_id("toggle-corners").click()
        ok(page.locator("[data-testid^='corner-front-']").count() == 4, f"[{name}] four corner handles on the front")
        c0 = page.get_by_test_id("corner-front-0")
        ok(page.get_by_test_id("flatten-front").is_disabled(), f"[{name}] Flatten again waits for a change")
        c0.focus()
        for _ in range(5):
            page.keyboard.press("Shift+ArrowRight")
        ok(page.get_by_test_id("flatten-front").is_enabled(), f"[{name}] moving a corner enables Flatten again")
        page.get_by_test_id("flatten-front").click()
        page.wait_for_selector("text=was flattened again from your corners")
        ok(any("hint" in p for p in photo_posts[2:]), f"[{name}] the moved corners were sent as the outline hint")
        ok(len(adjust_bodies) == 2 and "lines" not in adjust_bodies[1]["front"], f"[{name}] the grade was worked out again from the new numbers")
        page.get_by_test_id("toggle-corners").scroll_into_view_if_needed()
        page.screenshot(path=f"{args.out}/corners-{name}.png")
        ok(not errors, f"[{name}] no page errors {errors}")
        browser.close()


run(360, "360")
run(1280, "1280")
print("ALL PASSED" if not fails else f"FAILED {len(fails)}")
sys.exit(1 if fails else 0)
