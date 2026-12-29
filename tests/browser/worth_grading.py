"""Grade check "Is it worth grading?" with the fake API: pick the card from search (never guessed), raw and PSA 10/9/8 prices with their honest labels (Low data, No recent sales,
Not available), nothing worked out until the fee is entered, net and break-even from the numbers, grades in the estimated range marked, bad numbers refused politely,
360 / 390 / desktop with no sideways scrolling.
Run (dev server for the branch on :5199):  python tests/browser/worth_grading.py [--site http://localhost:5199]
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
ap.add_argument("--out", default="/tmp/worth-shots")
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



RESULT = {"ok": True, "grade": 9, "range": [8, 9], "confidence": "medium", "condition": "NM", "subscores": {
    "centering": {"score": 8, "text": "c"}, "corners": {"score": 9, "text": "c"}, "edges": {"score": 8, "text": "e"}, "surface": {"score": 9, "text": "s"}},
    "limits": "x", "asks": [], "disclaimer": "Estimated grade, not an official grade. We are not affiliated with PSA."}
PRICES = {"conditions": {
    "NEAR_MINT": {"price": 10.0, "status": "ok", "sales_30d": 30, "source": "TCGplayer", "last_sale": {"date": "2026-12-20"}},
    "LIGHTLY_PLAYED": {"price": None, "status": "none", "sales_30d": 0, "source": None, "last_sale": {"date": "2026-06-01T00:00:00"}},
    "MODERATELY_PLAYED": {"price": 6.0, "status": "low", "sales_30d": 3, "source": "TCGplayer", "last_sale": None},
    "HEAVILY_PLAYED": {"price": None, "status": "none", "sales_30d": 0, "source": None, "last_sale": None},
    "DAMAGED": {"price": None, "status": "none", "sales_30d": 0, "source": None, "last_sale": None}},
    "graded": [
        {"key": "PSA_10", "company": "PSA", "grade": "10", "source": "eBay", "price": 150.0, "last_sold": "2026-12-20", "last_price": 150.0, "sales_ever": 255, "approx": False, "status": "ok"},
        {"key": "PSA_9", "company": "PSA", "grade": "9", "source": "eBay", "price": 40.0, "last_sold": "2026-12-10", "last_price": 40.0, "sales_ever": 6, "approx": False, "status": "low"},
        {"key": "CGC_10", "company": "CGC", "grade": "10", "source": "eBay", "price": 999.0, "last_sold": "2026-12-10", "last_price": 999.0, "sales_ever": 60, "approx": False, "status": "ok"}]}
SEARCH = {"results": [{"poketrace_id": "abc-1", "name": "Absol ex", "set_name": "Team Magma vs Team Aqua", "image": None, "display_price": 10},
                      {"poketrace_id": "abc-2", "name": "Absol", "set_name": "Another Set", "image": None, "display_price": 1}], "next_cursor": None}


def run(width, name, rng=(8, 9)):
    phone = width < 640
    row_id = lambda g: f"worth-block-{g}" if phone else f"worth-row-{g}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
        api = FakeApi(logged_in=True)
        api.handlers.append(("POST", r"/grade-photo", lambda _a, _b: (200, GOOD)))
        api.handlers.append(("POST", r"/grade-check", lambda _a, _b: (200, {"ok": True, "front": GOOD, "back": {**GOOD, "side": "back"}, "result": {**RESULT, "range": list(rng)}})))
        api.handlers.append(("GET", r"/poketrace-search/.+", lambda _a, _b: (200, SEARCH)))
        asked = []
        api.handlers.append(("GET", r"/card-prices/.+", lambda _a, _b: (asked.append(1) or (200, PRICES))))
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
        page.wait_for_selector(f"text=Likely {rng[0]} to {rng[1]}")
        w = page.get_by_test_id("worth-grading")
        ok(w.get_by_role("heading", name="Is it worth grading?").count() == 1, f"[{name}] the section is on the result page")
        ok("not advice" in w.inner_text() and "postage and selling costs are extra" in w.inner_text(), f"[{name}] says estimate, not advice, and that postage and selling costs are extra")
        ok(not asked, f"[{name}] no price request before a card is chosen")
        page.get_by_test_id("worth-search").fill("absol")
        page.wait_for_selector("[data-testid=worth-results] button")
        ok(page.get_by_test_id("worth-results").locator("button").count() == 2 and not asked, f"[{name}] results are a list to choose from, nothing is picked for the person")
        page.get_by_test_id("worth-results").locator("button").first.click()
        page.wait_for_selector("[data-testid=worth-table]:visible, [data-testid=worth-blocks]:visible")
        ok(len(asked) == 1, f"[{name}] prices asked once for the chosen card")
        ok(page.get_by_test_id("worth-card").inner_text().startswith("Absol ex"), f"[{name}] the chosen card is shown")
        ok("$10.00" in page.get_by_test_id("worth-raw").inner_text(), f"[{name}] raw price of our condition (NM) shown")
        r10, r9, r8 = (page.get_by_test_id(row_id(g)).inner_text() for g in (10, 9, 8))
        ok("$150.00" in r10 and "999" not in r10, f"[{name}] PSA 10 price, other companies not used")
        ok("$40.00" in r9 and "Low data" in r9, f"[{name}] PSA 9 labelled Low data")
        ok("Not available" in r8, f"[{name}] PSA 8 with no data is shown as missing, not estimated")
        marked = ["In your estimated range" in t for t in (r10, r9, r8)]
        ok(marked == [10 <= rng[1] and 10 >= rng[0], 9 <= rng[1] and 9 >= rng[0], 8 <= rng[1] and 8 >= rng[0]], f"[{name}] only grades inside {rng[0]} to {rng[1]} are marked {marked}")
        ok("Enter the fee" in r10 and "Enter the fee" in r9, f"[{name}] nothing is worked out before the fee is entered")
        ok("Enter the grading fee" in page.get_by_test_id("worth-breakeven").inner_text(), f"[{name}] break-even waits for the fee")
        ok("Enter the fee for the service you would use. Current fees are on psacard.com." in w.inner_text() and "automated" not in w.inner_text() and page.get_by_test_id("worth-fee").input_value() == "", f"[{name}] no default fee; the hint is plain")
        page.get_by_test_id("worth-fee").fill("25")
        r10, r9 = (page.get_by_test_id(row_id(g)).inner_text() for g in (10, 9))
        ok("$125.00" in r10 and "+$115.00" in r10, f"[{name}] PSA 10: 150 - 25 = 125, +115 over raw {r10!r}")
        ok("$15.00" in r9 and "+$5.00" in r9, f"[{name}] PSA 9: 40 - 25 = 15, +5 over raw")
        ok("$35.00" in page.get_by_test_id("worth-breakeven").inner_text(), f"[{name}] break-even 10 + 25 = 35")
        page.get_by_label("Postage, all cards together (optional)").fill("30")
        page.get_by_label("Cards in the package").fill("3")
        page.get_by_label("Insurance per card (optional)").fill("2")
        page.get_by_label("Selling fee % (optional)").fill("10")
        ok("$51.11" in page.get_by_test_id("worth-breakeven").inner_text(), f"[{name}] break-even with postage split, insurance and selling fee: 10 + 37/0.9 = 51.11")
        page.get_by_label("Selling fee % (optional)").fill("100")
        ok("0 to 99" in w.inner_text() and "Enter the fee" in page.get_by_test_id(row_id(10)).inner_text(), f"[{name}] a bad number is refused and nothing is worked out from it")
        page.get_by_label("Selling fee % (optional)").fill("")
        page.get_by_test_id("worth-cond").select_option("LP")
        ok("No recent sales" in page.get_by_test_id("worth-raw").inner_text() and "2026-06-01" in page.get_by_test_id("worth-raw").inner_text(), f"[{name}] a raw condition with no recent sales says so")
        ok("No raw price" in page.get_by_test_id(row_id(10)).inner_text() and "no recent raw price" in page.get_by_test_id("worth-breakeven").inner_text(), f"[{name}] no raw price: no gain and no break-even")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling")
        page.get_by_test_id("worth-cond").select_option("NM")
        if rng[0] < 8:
            ok("grades under 8" in page.get_by_test_id("worth-low-range").inner_text() and "may come back there" in page.get_by_test_id("worth-low-range").inner_text(), f"[{name}] range {rng}: the plain sentence about grades under 8 is shown")
        else:
            ok(page.get_by_test_id("worth-low-range").count() == 0, f"[{name}] range {rng}: no sentence about grades under 8 (it is only said when true)")
        page.screenshot(path=f"{args.out}/worth-{name}.png", full_page=True)
        # a four-digit price: the answer to the question must lie fully inside the screen
        big = json.loads(json.dumps(PRICES))
        big["conditions"]["NEAR_MINT"]["price"] = 1500.0
        big["graded"][0]["price"] = 12345.67
        api.handlers.insert(0, ("GET", r"/card-prices/.+", lambda _a, _b: (200, big)))
        page.get_by_role("button", name="Not this card").click()
        page.get_by_test_id("worth-search").fill("absol")
        page.wait_for_selector("[data-testid=worth-results] button")
        page.get_by_test_id("worth-results").locator("button").first.click()
        page.wait_for_selector("[data-testid=worth-table]:visible, [data-testid=worth-blocks]:visible")
        page.get_by_test_id("worth-fee").fill("1250.50")
        page.wait_for_function("document.querySelector('[data-testid=worth-gain-10]') && document.querySelector('[data-testid=worth-gain-10]').innerText.includes('$')")
        for g in (10, 9):
            box = page.locator(f"[data-testid=worth-gain-{g}]:visible").bounding_box()
            ok(box is not None and box["x"] >= 0 and box["x"] + box["width"] <= width, f"[{name}] the answer for PSA {g} lies fully inside the screen {box}")
        txt = page.locator("[data-testid=worth-gain-10]:visible").inner_text()
        ok("10,000" in txt or "$10" in txt or "+$" in txt, f"[{name}] the four-digit answer is shown {txt!r}")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling with four-digit prices")
        page.get_by_label("Cards in the package").fill("2")
        page.get_by_role("button", name="Not this card").click()
        ok(page.get_by_test_id("worth-search").count() == 1, f"[{name}] the person can pick a different card")
        api.handlers.pop(0)
        page.get_by_test_id("worth-search").fill("absol")
        page.wait_for_selector("[data-testid=worth-results] button")
        page.get_by_test_id("worth-results").locator("button").first.click()
        page.wait_for_selector("[data-testid=worth-table]:visible, [data-testid=worth-blocks]:visible")
        page.get_by_role("button", name="Not this card").click()
        ok(page.get_by_test_id("worth-search").count() == 1, f"[{name}] the person can pick a different card")
        ok(not errors, f"[{name}] no page errors {errors}")
        browser.close()


for wdt, nm in ((360, "360"), (390, "390"), (1280, "desktop")):
    run(wdt, nm)
run(390, "390-low-range", rng=(6, 10))
print("\nFAILED: %d" % len(fails) if fails else "\nAll passed")
sys.exit(1 if fails else 0)
