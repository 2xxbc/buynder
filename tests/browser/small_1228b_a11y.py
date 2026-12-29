"""fix/small-1228b: three screen-reader fixes.
 (1) shared collection: "couldn't refresh" is said politely (its own status region that exists BEFORE the failure; the clock is not in it)
 (2) worth-grading fields: the hint is a polite live region, always the field's aria-describedby; a wrong number sets aria-invalid
 (3) weekly page with no article: the visible title is the page's one h1
Run (dev server for the branch on :5199):  python tests/browser/small_1228b_a11y.py [--site http://localhost:5199]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
args = ap.parse_args()
SITE = args.site
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def new_page(browser, api, width=390, clock=False):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    if clock:
        page.clock.install()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    return page


SHARED = {"owner_name": "alice", "expires_at": None, "generated_at": "2026-12-03T12:00:00Z", "show_paid": False, "include_collection": True, "include_watchlist": False,
          "collection": [], "watchlist": [], "trades": []}
GOOD = {"ok": True, "side": "front", "problems": [], "annotated": "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==", "measure": {"corners": {}}}
RESULT = {"ok": True, "grade": 9, "range": [8, 9], "confidence": "medium", "condition": "NM", "subscores": {k: {"score": 9, "text": "x"} for k in ("centering", "corners", "edges", "surface")},
          "limits": "x", "asks": [], "disclaimer": "Estimated grade, not an official grade. We are not affiliated with PSA."}
JPG = bytes.fromhex("ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c2837292c30313434341f27393d38323c2e333432ffc0000b080001000101011100ffc40014000100000000000000000000000000000000ffc40014100100000000000000000000000000000000ffda0008010100003f00d2cf20ffd9")

with sync_playwright() as p:
    b = p.chromium.launch()
    # (1) shared collection
    api = FakeApi(logged_in=True)
    broken = [False]
    api.handlers.append(("GET", r"/shared/(.+)", lambda _a, _b, t: (500, {"error": "x"}) if broken[0] else (200, SHARED)))
    page = new_page(b, api, clock=True)
    page.goto(SITE + "/shared/" + "a" * 43)
    page.wait_for_selector("text=Last updated")
    st = page.locator("[role=status]")
    ok(st.count() == 1 and st.get_attribute("aria-live") == "polite", "(1) a polite status region is in the page before anything fails")
    ok("Last updated" not in st.inner_text(), "(1) the clock is not inside the polite region")
    ok("couldn't refresh" not in page.inner_text("main"), "(1) nothing said while all is well")
    broken[0] = True
    page.clock.fast_forward(65000)
    page.wait_for_timeout(500)
    ok("couldn't refresh" in st.inner_text(), "(1) after a failed refresh the polite region holds \"couldn't refresh\"")
    page.context.close()
    # (3) weekly with no edition
    api = FakeApi(logged_in=False)
    page = new_page(b, api)
    page.goto(SITE + "/weekly", wait_until="networkidle")
    page.wait_for_selector("text=first weekly article is coming")
    h = page.locator("h1")
    ok(h.count() == 1 and "first weekly article" in h.inner_text(), "(3) the empty weekly page has one h1: its visible title")
    ok(page.evaluate("() => parseFloat(getComputedStyle((document.querySelector('h1') || document.body)).fontSize)") == 18.0, "(3) it keeps the look (18 px, as before)")
    page.context.close()
    # (2) worth-grading hints
    api = FakeApi(logged_in=True)
    api.handlers.append(("GET", r"/poketrace-search/.+", lambda _a, _b: (200, {"results": [{"poketrace_id": "abc-1", "name": "Absol ex", "set_name": "S", "image": None, "display_price": 10}], "next_cursor": None})))
    api.handlers.append(("GET", r"/card-prices/.+", lambda _a, _b: (200, {"conditions": {"NEAR_MINT": {"price": 10.0, "status": "ok", "sales_30d": 30, "source": "TCGplayer", "last_sale": None}},
                                                                          "graded": [{"key": "PSA_10", "company": "PSA", "grade": "10", "source": "eBay", "price": 150.0, "last_sold": "2026-12-20", "last_price": 150.0, "sales_ever": 255, "approx": False, "status": "ok"}]})))
    api.handlers.append(("POST", r"/grade-photo", lambda _a, _b: (200, GOOD)))
    api.handlers.append(("POST", r"/grade-check", lambda _a, _b: (200, {"ok": True, "front": GOOD, "back": {**GOOD, "side": "back"}, "result": RESULT})))
    page = new_page(b, api)
    page.goto(SITE + "/scanner?mode=grade")
    page.wait_for_selector("text=front of the card")
    fi = page.locator("input[type=file]").first
    fi.set_input_files({"name": "front.jpg", "mimeType": "image/jpeg", "buffer": JPG})
    page.wait_for_selector("text=The front photo looks good.")
    page.get_by_role("button", name="Next: photo of the back").click()
    page.wait_for_selector("text=back of the card")
    fi.set_input_files({"name": "back.jpg", "mimeType": "image/jpeg", "buffer": JPG})
    page.wait_for_selector("text=The back photo looks good.")
    page.get_by_role("button", name="Get the estimated grade").click()
    page.wait_for_selector("text=Likely 8 to 9")
    page.get_by_test_id("worth-search").fill("absol")
    page.wait_for_selector("[data-testid=worth-results] button")
    page.get_by_test_id("worth-results").locator("button").first.click()
    page.wait_for_selector("[data-testid=worth-table]:visible, [data-testid=worth-blocks]:visible")
    ins = page.get_by_label("Insurance per card (optional)")
    desc = lambda: page.evaluate("(el) => { const d = document.getElementById(el.getAttribute('aria-describedby') || ''); return d ? {live: d.getAttribute('aria-live'), text: d.textContent} : null }", ins.element_handle())  # noqa: E731
    d0 = desc()
    ok(d0 is not None and d0["live"] == "polite", f"(2) before a mistake the field already points to a polite hint region {d0}")
    ins.fill("xyz")
    d1 = desc()
    ok(ins.get_attribute("aria-invalid") == "true", "(2) a wrong number sets aria-invalid")
    ok(d1 and d1["live"] == "polite" and "Numbers only" in d1["text"], f"(2) and the hint (now filled in) is what the field is described by {d1}")
    fee = page.get_by_test_id("worth-fee")
    fee.fill("abc")
    ok(fee.get_attribute("aria-invalid") == "true" and page.evaluate("(el) => document.getElementById(el.getAttribute('aria-describedby')).getAttribute('aria-live')", fee.element_handle()) == "polite",
       "(2) the fee field too")
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
