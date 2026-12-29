"""Grade check "My saved grade checks" with a fake API: save a check by choice (numbers only, never a picture), the saved list on the first screen, entering the real grade,
the summary (one block per company, "too few" under 10), delete with a confirm, hidden when the table is not there, 360 / 390 / desktop with no sideways scrolling.
Run (dev server for the branch on :5199):  python tests/browser/grade_log.py [--site http://localhost:5199]
"""
import argparse
import json
import re
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/gradelog-shots")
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



PIC = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
OUTER = {"left": 40, "top": 40, "right": 670, "bottom": 920}
NOINNER = {"left": None, "top": None, "right": None, "bottom": None}
MEASURE = {"centering": {"lr": [50, 50], "tb": [50, 50], "widths": {}}, "edges": {}, "corners": {}, "surface": {"share": 0.0}}


def egate(side):
    """a photo whose centering lines are a guess: the person can confirm them and the grade is worked out again"""
    return {"ok": True, "side": side, "problems": [], "annotated": ANNOT, "measure": MEASURE,
            "editor": {"image": PIC, "size": [710, 960], "outer": dict(OUTER), "inner": dict(NOINNER), "measured": False}}


RESULT = {"ok": True, "grade": 8, "range": [7, 9], "confidence": "medium", "condition": "NM", "subscores": {
    "centering": {"score": 8, "text": "c"}, "corners": {"score": 9, "text": "c"}, "edges": {"score": 7, "text": "e"}, "surface": {"score": None, "text": "s"}},
    "limits": "x", "asks": [], "disclaimer": "Estimated grade, not an official grade. We are not affiliated with PSA."}


class Log:
    def __init__(self, available=True):
        self.available = available
        self.entries = []
        self.next = 1
        self.posts = []

    def summary(self):
        by = {}
        for e in self.entries:
            if e["real_grade"] is None:
                continue
            b = by.setdefault(e["real_company"], {"cards": 0, "exact": 0, "within_one": 0})
            b["cards"] += 1
            b["exact"] += e["our_grade"] == e["real_grade"]
            b["within_one"] += abs(e["our_grade"] - e["real_grade"]) <= 1
        for b in by.values():
            b["too_few"] = b["cards"] < 10
        return by

    def get(self, _a, _b):
        return 200, {"available": self.available, "entries": list(reversed(self.entries)), "summary": self.summary(), "min_for_summary": 10}

    def post(self, _a, body):
        self.posts.append(body)
        r = body["result"]
        self.entries.append({"id": self.next, "card_name": body["card_name"], "set_name": body.get("set_name") or None, "checked_on": body["local_day"], "our_grade": r["grade"],
                             "range": r["range"], "confidence": r["confidence"], "subscores": {k: v["score"] for k, v in r["subscores"].items()}, "code_version": "2026-12-28",
                             "real_company": None, "real_grade": None, "real_on": None})
        self.next += 1
        return 201, {"ok": True, "id": self.next - 1}

    def put(self, _a, body, eid):
        e = next(x for x in self.entries if x["id"] == int(eid))
        e["real_company"], e["real_grade"] = body.get("real_company"), body.get("real_grade")
        return 200, {"ok": True, "entry": e}

    def delete(self, _a, _b, eid):
        self.entries = [x for x in self.entries if x["id"] != int(eid)]
        return 200, {"ok": True}


def seed(log, n, company="PSA", ours=8, real=8.0):
    for i in range(n):
        log.entries.append({"id": log.next, "card_name": f"Card {log.next}", "set_name": "Set", "checked_on": "2026-12-2%d" % (i % 9), "our_grade": ours, "range": [ours - 1, ours + 1],
                            "confidence": "medium", "subscores": {"centering": 8, "corners": 8, "edges": 8, "surface": None}, "code_version": "2026-12-28",
                            "real_company": company, "real_grade": real, "real_on": "2026-12-28"})
        log.next += 1


def mount(api, log):
    api.handlers.append(("GET", r"/grade-log", log.get))
    api.handlers.append(("POST", r"/grade-log", log.post))
    api.handlers.append(("PUT", r"/grade-log/(\d+)", log.put))
    api.handlers.append(("DELETE", r"/grade-log/(\d+)", log.delete))


def run(width, name):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        log = Log()
        mount(api, log)
        api.handlers.append(("POST", r"/grade-photo", lambda _a, _b: (200, egate("front"))))
        api.handlers.append(("POST", r"/grade-check", lambda _a, _b: (200, {"ok": True, "front": egate("front"), "back": egate("back"), "result": RESULT})))
        api.handlers.append(("POST", r"/grade-adjust", lambda _a, _b: (200, {"ok": True, "result": {**RESULT, "grade": 6, "range": [5, 7]}})))
        page.route(f"{API_ORIGIN}/**", api.handle)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.site + "/scanner?mode=grade")
        page.wait_for_selector("text=front of the card")
        ok(page.get_by_test_id("saved-checks").count() == 0, f"[{name}] nothing saved yet: no list on the first screen")
        fi = page.locator("input[type=file]").first
        fi.set_input_files({"name": "front.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The front photo looks good.")
        page.get_by_role("button", name="Next: photo of the back").click()
        page.wait_for_selector("text=back of the card")
        fi.set_input_files({"name": "back.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        page.wait_for_selector("text=The back photo looks good.")
        page.get_by_role("button", name="Get the estimated grade").click()
        page.wait_for_selector("text=Likely 7 to 9")
        sc = page.get_by_test_id("save-check")
        ok("No photo is saved" in sc.inner_text() and "only you can see it" in sc.inner_text(), f"[{name}] says no photo is saved and only you can see it")
        ok(not log.posts, f"[{name}] nothing is saved until the person chooses to")
        sc.get_by_test_id("save-open").click()
        ok(sc.get_by_test_id("save-go").is_disabled(), f"[{name}] Save needs a card name")
        sc.get_by_test_id("save-name").fill("Absol ex")
        sc.get_by_test_id("save-go").click()
        page.wait_for_selector("[data-testid=save-done]")
        body = log.posts[0]
        ok(set(body) == {"card_name", "set_name", "local_day", "result"} and set(body["result"]) == {"grade", "range", "confidence", "subscores"}, f"[{name}] only the expected fields are sent {sorted(body)}")
        ok("data:image" not in json.dumps(body) and all(set(v) == {"score"} for v in body["result"]["subscores"].values()), f"[{name}] only numbers are sent, no picture, no text")
        ok(re.fullmatch(r"\d{4}-\d\d-\d\d", body["local_day"]) is not None, f"[{name}] the person's own day is sent")
        ok("Saved: 8, likely 7 to 9" in page.get_by_test_id("save-done").inner_text(), f"[{name}] says exactly which grade was saved")
        ok(page.get_by_test_id("save-changed").count() == 0, f"[{name}] nothing changed yet: no warning")
        page.get_by_test_id("confirm-front").click()
        page.get_by_test_id("confirm-back").click()
        page.get_by_test_id("adjust-update").click()
        page.wait_for_selector("[data-testid=save-changed]")
        ok("now 6, likely 5 to 7" in page.get_by_test_id("save-changed").inner_text() and "earlier 8" in page.get_by_test_id("save-changed").inner_text(), f"[{name}] after a change the page says the saved numbers are the old ones")
        page.get_by_test_id("save-open").click()
        page.get_by_test_id("save-name").fill("Absol ex")
        page.get_by_test_id("save-go").click()
        page.wait_for_function("document.querySelector('[data-testid=save-done]').innerText.includes('Saved: 6')")
        ok(len(log.posts) == 2 and log.posts[1]["result"]["grade"] == 6, f"[{name}] the new numbers are saved as another entry")
        ok(page.get_by_test_id("save-changed").count() == 0, f"[{name}] and the warning goes away")
        page.get_by_role("button", name="Check another card").click()
        page.wait_for_selector("[data-testid=saved-checks]")
        sv = page.get_by_test_id("saved-checks")
        ok("(2)" in sv.inner_text(), f"[{name}] the saved list shows both entries")
        sv.get_by_test_id("log-toggle").click()
        ok("No real grades entered yet" in sv.get_by_test_id("log-summary").inner_text(), f"[{name}] no real grade: no summary yet")
        ok("Not entered yet" in sv.get_by_test_id("log-real").first.inner_text(), f"[{name}] the real grade shows as not entered")
        sv.get_by_test_id("log-grade").first.select_option("9")
        sv.get_by_test_id("log-save-real").first.click()
        page.wait_for_function("document.querySelector('[data-testid=log-real]').innerText.includes('PSA 9')")
        first = sv.get_by_test_id("log-entry").first.inner_text()
        ok("1 above ours" in first or "3 above ours" in first, f"[{name}] ours next to the real one: 'above ours' {first!r}")
        ok("·" not in sv.inner_text() and re.search(r"\d{4}-\d\d-\d\d", sv.inner_text()) is None, f"[{name}] no dotted strings and no raw ISO dates in the entries")
        ok(re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, \d{4}", sv.inner_text()) is not None, f"[{name}] the day reads like Dec 28, 2026")
        ok("Centering" in first and "Not checked" in first, f"[{name}] the four scores are small labelled values, a missing one says Not checked")
        s = sv.get_by_test_id("log-summary-PSA").inner_text()
        ok("1 card," in s and ("0 exactly the same" in s) and ("1 within 1" in s or "within 1" in s) and "too few" in s, f"[{name}] summary: counts and 'too few' {s!r}")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling")
        page.screenshot(path=f"{args.out}/log-{name}.png", full_page=True)
        sv.get_by_role("button", name="Delete").first.click()
        sv.get_by_test_id("log-delete-yes").click()
        page.wait_for_function("document.querySelectorAll('[data-testid=log-entry]').length === 1")
        sv.get_by_role("button", name="Delete").first.click()
        sv.get_by_test_id("log-delete-yes").click()
        page.wait_for_function("document.querySelector('[data-testid=saved-checks]') === null")
        ok(log.entries == [], f"[{name}] delete asks first, then removes it")
        ok(not errors, f"[{name}] no page errors {errors}")

        # companies are never mixed; ten cards lift the "too few" note
        log2 = Log()
        seed(log2, 10, "PSA", 8, 8.0)
        seed(log2, 3, "CGC", 8, 9.0)
        api2 = FakeApi(logged_in=True)
        mount(api2, log2)
        api2.handlers.append(("POST", r"/grade-photo", lambda _a, _b: (200, GOOD)))
        p2 = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
        p2.route(f"{API_ORIGIN}/**", api2.handle)
        p2.goto(args.site + "/scanner?mode=grade")
        p2.wait_for_selector("[data-testid=saved-checks]")
        p2.get_by_test_id("log-toggle").click()
        a, b = p2.get_by_test_id("log-summary-PSA").inner_text(), p2.get_by_test_id("log-summary-CGC").inner_text()
        ok("10 cards, 10 exactly the same" in a and "too few" not in a, f"[{name}] ten PSA cards: no 'too few' note {a!r}")
        ok("3 cards, 0 exactly the same, 3 within 1" in b and "too few" in b, f"[{name}] CGC is counted on its own and is too few {b!r}")
        ok("never added together" in p2.get_by_test_id("log-summary").inner_text(), f"[{name}] says companies are never mixed")

        # the table is not there yet (migration not run): nothing shows
        log3 = Log(available=False)
        api3 = FakeApi(logged_in=True)
        mount(api3, log3)
        api3.handlers.append(("POST", r"/grade-photo", lambda _a, _b: (200, GOOD)))
        api3.handlers.append(("POST", r"/grade-check", lambda _a, _b: (200, {"ok": True, "front": GOOD, "back": {**GOOD, "side": "back"}, "result": RESULT})))
        p3 = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
        p3.route(f"{API_ORIGIN}/**", api3.handle)
        p3.goto(args.site + "/scanner?mode=grade")
        p3.wait_for_selector("text=front of the card")
        f3 = p3.locator("input[type=file]").first
        f3.set_input_files({"name": "front.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        p3.wait_for_selector("text=The front photo looks good.")
        p3.get_by_role("button", name="Next: photo of the back").click()
        p3.wait_for_selector("text=back of the card")
        f3.set_input_files({"name": "back.jpg", "mimeType": "image/jpeg", "buffer": JPG})
        p3.wait_for_selector("text=The back photo looks good.")
        p3.get_by_role("button", name="Get the estimated grade").click()
        p3.wait_for_selector("text=Likely 7 to 9")
        p3.wait_for_timeout(500)
        ok(p3.get_by_test_id("save-check").count() == 0, f"[{name}] without the database table the Save button is hidden")
        browser.close()


for w, n in ((360, "360"), (390, "390"), (1280, "desktop")):
    run(w, n)
print("\nFAILED: %d" % len(fails) if fails else "\nAll passed")
sys.exit(1 if fails else 0)
