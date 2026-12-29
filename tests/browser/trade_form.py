"""Log a trade form (fake API): the box titles sit inside the boxes (a screen-reader group label stays), picture + name + value + x stay in ONE row at 390 px
(at 360 only the value drops below the name), both boxes line up, 0 / 1 / 3 cards and long names at 360, 390, 768, 875 and 1280 px, the copy line shows the
day for the date text Flask really sends ("Sun, 27 Dec 2026 00:00:00 GMT") and never "null", one-way trades (cards on one side only) are sent, no cards at
all is refused on the page, and the list says "Nothing" for an empty side.
Run (dev server for the branch on :5199):  python tests/browser/trade_form.py [--site http://localhost:5199]
"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default=os.path.expanduser("~/buynder-screens/trade-form"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []
LONG = "Charizard ex Special Illustration Rare Alternate Art Promo"


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


# date_added exactly as Flask sends a MySQL datetime: RFC 2822 text, labelled GMT
COLLECTION = [
    {"collection_id": 11, "poketrace_id": "pt-one", "name": "One Card", "set_name": "S", "quantity": 1, "price_paid": 4.0, "card_condition": "NEAR_MINT", "date_added": "Sun, 27 Dec 2026 00:00:00 GMT", "image_url": ""},
    {"collection_id": 12, "poketrace_id": "pt-long", "name": LONG, "set_name": "S", "quantity": 2, "price_paid": 9.5, "card_condition": "LIGHTLY_PLAYED", "date_added": "Fri, 05 Jun 2026 13:45:10 GMT", "image_url": ""},
    {"collection_id": 13, "poketrace_id": "pt-nodate", "name": "No Date", "set_name": "S", "quantity": 1, "price_paid": None, "card_condition": "NEAR_MINT", "date_added": None, "image_url": ""},
    {"collection_id": 14, "poketrace_id": "pt-bad", "name": "Bad Date", "set_name": "S", "quantity": 1, "price_paid": None, "card_condition": "NEAR_MINT", "date_added": "not a date", "image_url": ""},
]
RESULTS = {"results": [{"poketrace_id": "pt-one", "name": "One Card", "set_name": "S", "image": "", "display_price": "5.00"},
                       {"poketrace_id": "pt-long", "name": LONG, "set_name": "S", "image": "", "display_price": "120.00"},
                       {"poketrace_id": "pt-nodate", "name": "No Date", "set_name": "S", "image": "", "display_price": "2.00"},
                       {"poketrace_id": "pt-bad", "name": "Bad Date", "set_name": "S", "image": "", "display_price": "2.00"}]}


def go(width):
    pw = sync_playwright().start()
    browser = pw.chromium.launch()
    page = browser.new_context(viewport={"width": width, "height": 900}, timezone_id="America/New_York", reduced_motion="reduce").new_page()
    api = FakeApi(logged_in=True)
    posted = []
    api.handlers.append(("GET", r"/trades", lambda _a, _b: (200, {"trades": [
        {"id": 1, "trade_date": "2026-12-01", "cash_amount": 8, "cash_direction": "received", "notes": "", "gave_cards": [{"name": "Old", "agreed": 5, "market_now": 6}],
         "got_cards": [], "gave_market_total": 6, "got_market_total": None, "pct_now": 33.3, "net_now": 2},
        {"id": 2, "trade_date": "2026-12-02", "cash_amount": 0, "cash_direction": "none", "notes": "", "gave_cards": [], "got_cards": [{"name": "Gift", "agreed": None, "market_now": 7}],
         "gave_market_total": None, "got_market_total": 7, "pct_now": None, "net_now": 7}]})))
    api.handlers.append(("GET", r"/collection", lambda _a, _b: (200, COLLECTION)))
    api.handlers.append(("GET", r"/poketrace-search/.*", lambda _a, _b: (200, RESULTS)))
    api.handlers.append(("POST", r"/save-card-poketrace/.*", lambda _a, _b: (200, {"product_id": 1})))
    api.handlers.append(("POST", r"/log-trade", lambda _a, body: (posted.append(body), (200, {"success": True, "not_removed": []}))[1]))
    page.route(f"{API_ORIGIN}/**", api.handle)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    dialogs = []
    page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
    page.goto(args.site + "/trades")
    page.wait_for_selector("text=Dec 1, 2026")
    return pw, browser, page, posted, dialogs, errors


def add(page, i, term, pick):
    side = page.locator("fieldset").nth(i)
    side.get_by_placeholder("Search a card to add…").fill(term)
    side.locator("ul.absolute button", has_text=pick).first.click(timeout=10000)
    page.wait_for_timeout(150)


def layout(width):
    n = str(width)
    pw, browser, page, posted, dialogs, errors = go(width)
    body = page.inner_text("body")
    ok(body.count("Nothing") >= 2, f"[{n}] an empty side in the list says Nothing")
    page.get_by_role("button", name="Log a trade").click()
    boxes = page.locator("fieldset")
    ok(boxes.count() == 2, f"[{n}] two boxes")
    for i, title in enumerate(("Cards you gave away", "Cards you received")):
        ok(boxes.nth(i).locator("legend.sr-only").inner_text() == title, f"[{n}] box {i + 1} keeps a group label for screen readers")
        vis = boxes.nth(i).locator("p[aria-hidden=true]").first
        vb, sb = vis.bounding_box(), boxes.nth(i).get_by_placeholder("Search a card to add…").bounding_box()
        fb = boxes.nth(i).bounding_box()
        ok(vis.inner_text() == title and vb["y"] >= fb["y"] + 6 and vb["y"] + vb["height"] <= sb["y"], f"[{n}] box {i + 1} title is inside the box, above the search field")
    if width >= 768:
        b0, b1 = boxes.nth(0).bounding_box(), boxes.nth(1).bounding_box()
        ok(abs(b0["y"] - b1["y"]) < 1 and abs(b0["height"] - b1["height"]) < 1, f"[{n}] both boxes line up (same top and height)")
    page.screenshot(path=f"{args.out}/form-0-cards-{n}.png", full_page=True)
    add(page, 0, "one", "One Card")
    page.screenshot(path=f"{args.out}/form-1-card-{n}.png", full_page=True)
    add(page, 0, "long", "Charizard")
    add(page, 1, "no", "No Date")
    add(page, 1, "bad", "Bad Date")
    page.get_by_test_id("copy-picker").first.wait_for(state="visible") if page.get_by_test_id("copy-picker").count() else None
    rows = page.locator("fieldset").nth(0).locator("li.\\@container")
    for r in range(rows.count()):
        row = rows.nth(r)
        img, nm, val, x = row.locator("img, svg").first, row.locator("p.font-semibold"), row.get_by_placeholder("Value $"), row.get_by_role("button", name="Remove")
        nb, vb2, xb = nm.bounding_box(), val.bounding_box(), x.bounding_box()
        one_row = abs(vb2["y"] - nb["y"]) < nb["height"] and abs(xb["y"] - nb["y"]) < nb["height"] + 12
        if width >= 390:
            ok(one_row and nb["width"] >= 60, f"[{n}] picture, name, value and x are in one row (name {round(nb['width'])} px)")
        else:
            ok(vb2["y"] > nb["y"] and abs(xb["y"] - nb["y"]) < nb["height"] + 12 and vb2["width"] >= 100, f"[{n}] narrow: only the value drops below the name (value {round(vb2['width'])} px)")
        ok(vb2["x"] >= 0 and vb2["x"] + vb2["width"] <= width and xb["x"] + xb["width"] <= width, f"[{n}] row {r + 1} stays on screen")
    ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{n}] no sideways scrolling")
    page.screenshot(path=f"{args.out}/form-3-cards-{n}.png", full_page=True)
    ok(not errors, f"[{n}] no page errors {errors}")
    browser.close()
    pw.stop()


def dates_and_oneway():
    pw, browser, page, posted, dialogs, errors = go(390)
    page.get_by_role("button", name="Log a trade").click()
    add(page, 0, "one", "One Card")
    t = page.locator("fieldset").nth(0).inner_text()
    ok("added Dec 26, 2026" in t, f"[dates] a copy added at 00:00 GMT on Dec 27 shows the visitor's own day (New York: Dec 26) ({[x for x in t.splitlines() if 'leaves' in x]})")
    ok("null" not in t and "Invalid" not in t and "undefined" not in t, "[dates] no 'null' / 'Invalid Date' in the copy line")
    add(page, 0, "no date", "No Date")
    add(page, 0, "bad", "Bad Date")
    t = page.locator("fieldset").nth(0).inner_text()
    after = t.split("No Date", 1)[1]
    ok("added" not in after and "null" not in t and "Invalid" not in t, "[dates] a missing or unreadable date is left out, never printed")
    # one-way: only a card given away, with cash
    page.get_by_role("button", name="Cancel").click()
    page.get_by_role("button", name="Log a trade").click()
    dialogs.clear()
    page.get_by_role("button", name="Save trade").click()
    page.wait_for_timeout(300)
    ok(any("at least one card" in d for d in dialogs) and not posted, "[oneway] no cards at all is stopped on the page")
    add(page, 0, "one", "One Card")
    page.get_by_label("Cash involved?").select_option("received")
    page.get_by_label("Cash amount").fill("8")
    dialogs.clear()
    page.get_by_role("button", name="Save trade").click()
    page.wait_for_timeout(500)
    ok(len(posted) == 1 and len(posted[0]["gave"]) == 1 and posted[0]["got"] == [], "[oneway] a card given away with cards on one side only is sent")
    ok(not dialogs, f"[oneway] no error shown ({dialogs})")
    # only a card received (gift)
    page.get_by_role("button", name="Log a trade").click()
    add(page, 1, "one", "One Card")
    page.get_by_role("button", name="Save trade").click()
    page.wait_for_timeout(500)
    ok(len(posted) == 2 and posted[1]["gave"] == [] and len(posted[1]["got"]) == 1, "[oneway] a card received only (a gift) is sent")
    ok(not errors, f"[oneway] no page errors {errors}")
    browser.close()
    pw.stop()


for w in (360, 390, 768, 875, 1280):
    layout(w)
dates_and_oneway()
print("ALL PASSED" if not fails else f"FAILED {len(fails)}")
sys.exit(1 if fails else 0)
