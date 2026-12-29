"""Grade check "Look at the surface yourself": optional, skippable, short plain questions (scratches, dents, creases per side); an answer is sent with the numbers
to /grade-adjust and the page says which part of the surface score came from the photos and which from the person; Skip puts it back; 360 / 390 / desktop with no
sideways scrolling and 44 px answer buttons.
Run (dev server for the branch on :5199):  python tests/browser/surface_question.py [--site http://localhost:5199]
"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/surface-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
JPG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffc400b5100002010303020403050504040000017d01020300041105122131410613516107227114328191a1082342b1c11552d1f02433627282090a161718191a25262728292a3435363738393a434445464748494a535455565758595a636465666768696a737475767778797a838485868788898a92939495969798999aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7f8f9faffda0008010100003f00fbfcffd9")
ANNOT = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


GOOD = {"ok": True, "side": "front", "problems": [], "annotated": ANNOT, "measure": {"corners": {}}}



def result(surface, text, source=None, asks=()):
    sub = {"centering": {"score": 8, "text": "c"}, "corners": {"score": 9, "text": "c"}, "edges": {"score": 8, "text": "e"}, "surface": {"score": surface, "text": text}}
    if source:
        sub["surface"]["source"] = source
    return {"ok": True, "grade": 8, "range": [7, 9], "confidence": "medium", "condition": "NM", "subscores": sub, "limits": "x", "asks": list(asks),
            "disclaimer": "Estimated grade, not an official grade. We are not affiliated with PSA."}


def queue(*answers):
    q = list(answers)
    return lambda _a, _b: q.pop(0) if q else (500, {"error": "unexpected call"})


def run(width, name):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        bodies = []

        def adjust(_a, body):
            bodies.append(body)
            ans = body.get("answers") or {}
            if ans:
                src = {"photos": 9, "you": 5, "text": "Surface score 9 comes from the photos; the answers you gave lowered it to 5."}
                return 200, {"ok": True, "result": result(5, "Surface text. " + src["text"], src, ["You said deep scratches on the front."])}
            return 200, {"ok": True, "result": result(9, "Surface text.")}
        api.handlers.append(("POST", r"/grade-photo", lambda _a, _b: (200, GOOD)))
        api.handlers.append(("POST", r"/grade-check", lambda _a, _b: (200, {"ok": True, "front": GOOD, "back": {**GOOD, "side": "back"}, "result": result(9, "Surface text.")})))
        api.handlers.append(("POST", r"/grade-adjust", adjust))
        page.route(f"{API_ORIGIN}/**", api.handle)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.site + "/scanner?mode=grade")
        page.wait_for_selector("text=front of the card")
        fi = page.locator("input[type=file]").first
        fi.set_input_files({"name": "front.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The front photo looks good.")
        page.get_by_role("button", name="Next: photo of the back").click()
        page.wait_for_selector("text=back of the card")
        fi.set_input_files({"name": "back.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The back photo looks good.")
        page.get_by_role("button", name="Get the estimated grade").click()
        page.wait_for_selector("text=Likely 7 to 9")
        q = page.get_by_test_id("surface-question")
        ok(q.get_by_role("heading", name="Your own look under a lamp (optional)").count() == 1, f"[{name}] the optional question is on the result page")
        txt = q.inner_text()
        ok("only lower" in txt and "Skip it and nothing changes" in txt and "Nothing is saved" in txt, f"[{name}] it says an answer only lowers, skipping changes nothing, nothing is saved")
        ok("Tilt the card under a lamp" in txt, f"[{name}] it tells the person to tilt the card under a lamp")
        ok(q.get_by_role("group").count() == 6, f"[{name}] three short questions per side (scratches, dents, creases), front and back")
        ok("Light: only when tilted" in txt and "Clear: seen straight on" in txt, f"[{name}] creases are asked in crease words, not 'deep'")
        ok("The surface score comes from the photos only." in page.get_by_test_id("surface-source").inner_text(), f"[{name}] before any answer: from the photos only")
        sizes = page.evaluate("[...document.querySelectorAll('[data-testid=surface-question] label')].map(l => l.getBoundingClientRect().height)")
        ok(min(sizes) >= 43.5, f"[{name}] every answer button is at least 44 px tall {min(sizes)}")
        ok(not bodies, f"[{name}] nothing is sent before an answer")
        q.get_by_test_id("surface-front-scratches").get_by_text("Deep").click()
        page.wait_for_selector("text=answers you gave lowered it to 5")
        ok(bodies and bodies[-1]["answers"] == {"front": {"scratches": "deep"}}, f"[{name}] the answer is sent with the numbers {bodies[-1:]}")
        am = page.get_by_test_id("adjust-msg").inner_text()
        ok(am.startswith("Updated: 8, likely 7 to 9."), f"[{name}] after an answer the message says the grade and range, not only Updated {am!r}")
        src = page.get_by_test_id("surface-source").inner_text()
        ok("comes from the photos" in src and "Part of this score is your own answer, not the photos." in src, f"[{name}] the page says which part came from the photos and which from the person")
        ok(q.get_by_test_id("surface-front-scratches").get_by_role("radio", name="Deep").is_checked(), f"[{name}] the answer stays selected")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling")
        page.screenshot(path=f"{args.out}/surface-{name}.png", full_page=True)
        # keyboard: arrows move inside the group
        q.get_by_test_id("surface-back-creases").get_by_text("Clear: seen straight on").click()
        page.wait_for_timeout(400)
        ok(bodies[-1]["answers"]["back"] == {"creases": "clear"} and bodies[-1]["answers"]["front"] == {"scratches": "deep"}, f"[{name}] answers add up")
        q.get_by_test_id("surface-front-scratches").get_by_role("button", name="Skip").click()
        q.get_by_test_id("surface-back-creases").get_by_role("button", name="Skip").click()
        page.wait_for_function("document.querySelector('[data-testid=surface-source]').innerText.includes('photos only')")
        ok(bodies[-1]["answers"] == {}, f"[{name}] Skip on every answer puts it all back {bodies[-1:]}")
        ok(not errors, f"[{name}] no page errors {errors}")
        browser.close()


for w, n in ((360, "360"), (390, "390"), (1280, "desktop")):
    run(w, n)
print("\nFAILED: %d" % len(fails) if fails else "\nAll passed")
sys.exit(1 if fails else 0)
