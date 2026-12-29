"""Grade check in the scanner, with the fake API: the Price / Grade check choice, front then back with the photo gate
(retake asks, wrong side), the estimated grade with sub-scores and the honest label, keyboard focus, 360 px and desktop,
and the Price scan still opening unchanged.
Run (dev server for the branch on :5199):  ~/pw/bin/python tests/browser/grade_check_flow.py [--site http://localhost:5199]
"""
import argparse
import re
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/grade-shots")
args = ap.parse_args()
ORIGIN = "/".join(args.site.split("/")[:3])        # the page's own origin (scheme://host:port), never a typed-in port
os.makedirs(args.out, exist_ok=True)
JPG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbfcffd9")
ANNOT = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


GOOD = {"ok": True, "side": "front", "problems": [], "annotated": ANNOT}
RESULT = {"ok": True, "front": {**GOOD, "marks": 2}, "back": {**GOOD, "side": "back", "marks": 0}, "result": {
    "ok": True, "grade": 8, "range": [8, 9], "confidence": "medium", "condition": "NM",
    "subscores": {
        "centering": {"score": 8, "text": "Front: left/right 62/38, top/bottom 51/49."},
        "corners": {"score": 9, "text": "Corners look sharp and clean."},
        "edges": {"score": 8, "text": "Edges that could be seen look clean.", "cap_note": "8 is the most we give when part of it could not be checked. We did not find wear."},
        "surface": {"score": 9, "text": "No scratches or print lines found on the back.", "confidence": "medium"}},
    "unchecked": {"front": [], "back": ["corners", "edges"]},
    "limits": "Cannot see creases, bends, ink loss or marks that are not in the photos.", "asks": [],
    "disclaimer": "Estimated grade, not an official grade. We are not affiliated with PSA."}}


def script(api, *answers):
    queue = list(answers)

    def handler(_api, _body):
        return queue.pop(0) if queue else (500, {"error": "unexpected call"})
    return handler


def run(width, name):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce")
        page = ctx.new_page()
        api = FakeApi(logged_in=True)
        photo_answers = [
            (200, {"ok": False, "side": "front", "problems": [{"code": "blurry", "text": "This photo is blurry. Hold still, tap the card to focus and retake it."}, {"code": "glare", "text": "Glare on the lower left. Tilt the card a little or move the light, then retake."}]}),
            (200, GOOD),
            (200, {"ok": False, "side": "back", "problems": [{"code": "wrong_side", "text": "That looks like the front, please flip the card and take the back."}]}),
            (200, {**GOOD, "side": "back"}),
        ]
        api.handlers.append(("POST", r"/grade-photo", script(api, *photo_answers)))
        api.handlers.append(("POST", r"/grade-check", script(api, (200, RESULT))))
        page.route(f"{API_ORIGIN}/**", api.handle)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.site + "/scanner")
        page.wait_for_selector("h1")
        radios = page.get_by_role("radio")
        ok(radios.count() == 2, f"[{name}] two choices: Price and Grade check")
        ok(page.get_by_role("radio", name="Price").get_attribute("aria-checked") == "true", f"[{name}] Price is the default")
        ok(page.get_by_role("heading", name="Scan a card").count() == 1, f"[{name}] the Price scan opens unchanged")
        reached = False
        for _ in range(25):                                    # Tab through the header until the choice is focused
            page.keyboard.press("Tab")
            if page.evaluate("document.activeElement && document.activeElement.getAttribute('role')") == "radio":
                reached = True
                break
        ok(reached, f"[{name}] choice is reachable by keyboard")
        page.get_by_role("radio", name="Grade check").click()
        page.wait_for_selector("text=front of the card")
        ok("mode=grade" in page.url, f"[{name}] the choice is in the address")
        ok(page.get_by_text("Estimated grade, not an official grade. We are not affiliated with PSA.").count() >= 1, f"[{name}] honest label shown before any photo")
        ok(page.evaluate("document.activeElement.tagName") == "H1", f"[{name}] focus moves to the step heading")
        file_input = page.locator("input[type=file]")
        file_input.set_input_files({"name": "front.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=Please retake this photo")
        ok(page.get_by_test_id("retake-reason").inner_text().startswith("This photo is blurry") and page.get_by_text("Glare on the lower left").count() == 0 and "1 more thing" in page.get_by_test_id("retake-box").inner_text(), f"[{name}] the retake gives ONE specific reason first and counts the rest")
        ok(page.evaluate("document.activeElement.dataset.testid") == "retake-box", f"[{name}] focus moves to the reason")
        ok(page.get_by_role("button", name="Next: photo of the back").count() == 0, f"[{name}] no Next while the photo is refused")
        ok(page.get_by_text("How to take a grading photo").count() == 1 and page.get_by_test_id("photo-tips").get_by_text("Take the card out of its sleeve").is_visible(), f"[{name}] tip card shows on a refusal")
        file_input.set_input_files({"name": "front2.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The front photo looks good.")
        page.get_by_role("button", name="Next: photo of the back").click()
        page.wait_for_selector("text=back of the card")
        ok(page.evaluate("document.activeElement.tagName") == "H1", f"[{name}] focus moves to the back step")
        file_input.set_input_files({"name": "back.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=please flip the card")
        ok(page.get_by_role("button", name="Get the estimated grade").count() == 0, f"[{name}] wrong side is refused")
        file_input.set_input_files({"name": "back2.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The back photo looks good.")
        page.screenshot(path=f"{args.out}/step-back-{name}.png")
        page.get_by_role("button", name="Get the estimated grade").click()
        page.wait_for_selector("text=Likely 8 to 9")
        ok(page.get_by_label("Estimated grade 8 out of 10").count() == 1, f"[{name}] grade shown with a range")
        ok(page.get_by_text("Medium confidence").count() == 1, f"[{name}] confidence shown")
        for sub in ("Centering", "Corners", "Edges", "Surface"):
            ok(page.get_by_role("heading", name=sub).count() == 1, f"[{name}] sub-score {sub}")
        ok(page.get_by_text("Front: left/right 62/38").count() == 1, f"[{name}] centering explained in plain words")
        ok(page.get_by_text("not an official grade").count() >= 1, f"[{name}] result carries the honest label")
        ok(page.get_by_alt_text("Straightened front of the card, with problem spots circled").count() == 1, f"[{name}] marked photo has alt text")
        ok(page.get_by_text("Back: corners and edges could not be checked. Nothing is circled").count() == 1 and page.get_by_alt_text("Straightened back of the card, with nothing circled; corners and edges could not be checked").count() == 1, f"[{name}] a picture with no circles does not say circled or clean")
        ok(page.get_by_text("8 is the most we give when part of it could not be checked. We did not find wear.").count() == 1, f"[{name}] a capped score is explained next to the number")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling")
        page.screenshot(path=f"{args.out}/result-{name}.png", full_page=True)
        page.get_by_role("button", name="Check another card").click()
        page.wait_for_selector("text=front of the card")
        page.get_by_role("radio", name="Price").click()
        page.wait_for_selector("text=Scan a card")
        ok("mode=grade" not in page.url, f"[{name}] switching back to Price drops the grade address")
        ok(not errors, f"[{name}] no page errors {errors}")
        browser.close()


def run_errors():
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_context(viewport={"width": 360, "height": 800}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        api.handlers.append(("POST", r"/grade-photo", script(api, (503, {"error": "Grade check is not available right now. Please try again later."}), (200, GOOD))))
        api.handlers.append(("POST", r"/grade-check", script(api, (200, {**RESULT, "result": {**RESULT["result"], "confidence": "low", "asks": ["Add a photo of the back: edge whitening and scratches show best there."]}}))))
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.goto(args.site + "/scanner?mode=grade")
        page.wait_for_selector("text=front of the card")
        file_input = page.locator("input[type=file]")
        file_input.set_input_files({"name": "f.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=not available right now")
        ok(page.get_by_role("alert").count() >= 1, "[errors] a service problem is announced")
        file_input.set_input_files({"name": "f.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The front photo looks good.")
        page.get_by_role("button", name="Next: photo of the back").click()
        page.get_by_role("button", name="Estimate from the front only").click()
        page.wait_for_selector("text=Low confidence")
        ok(page.get_by_text("Add a photo of the back").count() == 1, "[errors] front-only result asks for the back")
        browser.close()


def jpeg_size(buf):
    """(width, height) of the first baseline/progressive JPEG found inside a multipart body."""
    i = buf.find(b"\xff\xd8")
    while i != -1 and i < len(buf) - 12:
        j = i + 2
        while j < len(buf) - 9 and buf[j] == 0xFF:
            marker, length = buf[j + 1], int.from_bytes(buf[j + 2:j + 4], "big")
            if marker in (0xC0, 0xC1, 0xC2):
                return int.from_bytes(buf[j + 7:j + 9], "big"), int.from_bytes(buf[j + 5:j + 7], "big")
            j += 2 + length
        i = buf.find(b"\xff\xd8", i + 2)
    return None


def run_upload():
    """An iPhone-sized photo (4032 x 3024, noisy so it is several MB) is shrunk in the browser before it is sent, and each
    kind of failure gets its own message (no connection, a non-JSON 502 page, a 413, a reply that is not JSON at all)."""
    import base64
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce").new_page()
        big_b64 = page.evaluate("""async () => {
            const c = document.createElement('canvas'); c.width = 4032; c.height = 3024
            const x = c.getContext('2d'); const d = x.createImageData(c.width, c.height)
            for (let i = 0; i < d.data.length; i += 4) { const v = (Math.random() * 255) | 0; d.data[i] = v; d.data[i+1] = 255 - v; d.data[i+2] = (v * 7) & 255; d.data[i+3] = 255 }
            x.putImageData(d, 0, 0)
            const blob = await new Promise(r => c.toBlob(r, 'image/jpeg', 0.95))
            const buf = new Uint8Array(await blob.arrayBuffer()); let s = ''
            for (let i = 0; i < buf.length; i += 32768) s += String.fromCharCode.apply(null, buf.subarray(i, i + 32768))
            return btoa(s)
        }""")
        big = base64.b64decode(big_b64)
        ok(len(big) > 4_000_000, f"[upload] test photo is phone-sized ({len(big) / 1e6:.1f} MB, 4032 x 3024)")
        sent = []
        api = FakeApi(logged_in=True)
        api.handlers.append(("POST", r"/grade-photo", script(api, (200, GOOD))))
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.on("request", lambda r: sent.append(r.post_data_buffer) if r.method == "POST" and "/grade-photo" in r.url else None)
        page.goto(args.site + "/scanner?mode=grade")
        page.wait_for_selector("text=front of the card")
        file_input = page.locator("input[type=file]")
        file_input.set_input_files({"name": "IMG_0001.jpg", "mimeType": "image/jpeg", "buffer": big})
        page.wait_for_selector("text=The front photo looks good.")
        body = sent[-1] if sent else b""
        dims = jpeg_size(body)
        ok(0 < len(body) < len(big) / 2 and len(body) < 3_000_000, f"[upload] photo shrunk before sending ({len(big) / 1e6:.1f} MB -> {len(body) / 1e6:.2f} MB)")
        ok(dims is not None and max(dims) <= 2400 and dims[0] > dims[1], f"[upload] long side at most 2400 px and landscape kept: {dims}")
        browser.close()

        cases = [
            ("no connection", lambda route, req: route.abort("failed"), "Could not reach the server"),
            ("a 502 error page", lambda route, req: route.fulfill(status=502, content_type="text/html", body="<html>Bad gateway</html>", headers={"Access-Control-Allow-Origin": ORIGIN, "Access-Control-Allow-Credentials": "true"}), "took too long or is busy (error 502)"),
            ("a 524 error page", lambda route, req: route.fulfill(status=524, content_type="text/html", body="<html>timeout</html>", headers={"Access-Control-Allow-Origin": ORIGIN, "Access-Control-Allow-Credentials": "true"}), "(error 524)"),
            ("a 413 with no JSON", lambda route, req: route.fulfill(status=413, content_type="text/html", body="too big", headers={"Access-Control-Allow-Origin": ORIGIN, "Access-Control-Allow-Credentials": "true"}), "too big to send"),
            ("a 200 that is not JSON", lambda route, req: route.fulfill(status=200, content_type="text/html", body="<html>hi</html>", headers={"Access-Control-Allow-Origin": ORIGIN, "Access-Control-Allow-Credentials": "true"}), "could not read (error 200)"),
        ]
        browser = pw.chromium.launch()
        for name, fulfil, expect in cases:
            page = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce").new_page()
            api = FakeApi(logged_in=True)
            page.route(f"{API_ORIGIN}/**", api.handle)
            page.route(re.compile(r".*/grade-photo$"), lambda route, req, f=fulfil: f(route, req) if req.method == "POST" else route.fallback())
            page.goto(args.site + "/scanner?mode=grade")
            page.wait_for_selector("text=front of the card")
            page.locator("input[type=file]").set_input_files({"name": "f.jpg", "mimeType": "image/jpeg", "buffer": JPG})
            try:
                page.wait_for_selector(f"text={expect}", timeout=8000)
                ok(True, f"[upload] {name}: message says \"{expect}\"")
            except Exception:
                ok(False, f"[upload] {name}: expected \"{expect}\", page shows: {page.get_by_role('alert').all_inner_texts()}")
        browser.close()


def run_own_photo():
    """The picture under a refused photo is always the owner's own photo (a blob: address), never a server-made crop. A found
    card's outline is drawn on top; when the edges were not found there is one honest message and no outline."""
    tilted = {"ok": False, "side": "front", "problems": [{"code": "tilted", "text": "The card looks tilted."}],
              "outline": [[0.2, 0.1], [0.8, 0.12], [0.78, 0.9], [0.22, 0.88]], "preview": "data:image/jpeg;base64,AAAA"}
    nocard = {"ok": False, "side": "front", "problems": [{"code": "no_card", "text": "I could not find the card's edges in this photo."}]}
    for width in (360, 1280):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce").new_page()
            api = FakeApi(logged_in=True)
            api.handlers.append(("POST", r"/grade-photo", script(api, (200, tilted), (200, nocard))))
            page.route(f"{API_ORIGIN}/**", api.handle)
            page.goto(args.site + "/scanner?mode=grade")
            page.wait_for_selector("h1")
            file_input = page.locator("input[type=file]")
            file_input.set_input_files({"name": "a.jpg", "mimeType": "image/jpeg", "buffer": JPG})
            page.wait_for_selector("text=The card looks tilted.")
            img = page.get_by_alt_text("Your front photo")
            ok(img.get_attribute("src").startswith("blob:"), f"[own photo {width}] shows the owner's own photo, not a server crop")
            ok(page.locator("svg polygon").count() == 1, f"[own photo {width}] the found outline is drawn over the photo")
            file_input.set_input_files({"name": "b.jpg", "mimeType": "image/jpeg", "buffer": JPG})
            page.wait_for_selector("text=I could not find the card's edges")
            ok(page.get_by_alt_text("Your front photo").get_attribute("src").startswith("blob:"), f"[own photo {width}] still the owner's photo when no card was found")
            ok(page.locator("svg polygon").count() == 0, f"[own photo {width}] no outline when no card was found")
            ok(page.get_by_text("The card looks tilted").count() + page.get_by_text("tilted too far").count() + page.get_by_text("Take a closer photo").count() == 0, f"[own photo {width}] no tilted/too small guess when no card was found")
            browser.close()


run(360, "360")
run(1280, "desktop")
run_errors()
run_upload()
run_own_photo()
print("FAILED" if fails else "ALL PASSED", len(fails))
sys.exit(1 if fails else 0)
