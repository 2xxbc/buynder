"""Trades and Shared pages with the fake API, in the America/New_York time zone (where plain dates and UTC times used to be wrong):
a plain trade date shows the same day, the form's default date is the local day (even late in the evening), a blank agreed value is sent as blank
(a typed 0 as 0), the copy picker for the card given, the "not owned" note, the delete confirm text, a form that is not squeezed at 360/768/875/1280 px,
the Shared page: viewer list + guest count + the empty message, and the time left on a link (days past 48 hours).
Run (dev server for the branch on :5199):  ~/pw/bin/python tests/browser/trades_shared.py [--site http://localhost:5199]
"""
import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default=os.path.expanduser("~/buynder-screens/trades-shared"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def utc_iso(delta):
    return (datetime.now(timezone.utc).replace(tzinfo=None) + delta).replace(microsecond=0).isoformat()      # like the server: UTC, no zone


COLLECTION = [
    {"collection_id": 11, "poketrace_id": "pt-dup", "name": "Dup Card", "set_name": "S", "quantity": 1, "price_paid": 4.0, "card_condition": "NEAR_MINT", "date_added": "2026-01-05T00:00:00", "image_url": ""},
    {"collection_id": 12, "poketrace_id": "pt-dup", "name": "Dup Card", "set_name": "S", "quantity": 2, "price_paid": 9.5, "card_condition": "LIGHTLY_PLAYED", "date_added": "2026-06-07T00:00:00", "image_url": ""},
    {"collection_id": 13, "poketrace_id": "pt-one", "name": "One Card", "set_name": "S", "quantity": 1, "price_paid": None, "card_condition": "NEAR_MINT", "date_added": "2026-03-01T00:00:00", "image_url": ""},
]
RESULTS = {"results": [{"poketrace_id": "pt-dup", "name": "Dup Card", "set_name": "S", "image": "", "display_price": "10.00"},
                       {"poketrace_id": "pt-one", "name": "One Card", "set_name": "S", "image": "", "display_price": "5.00"},
                       {"poketrace_id": "pt-none", "name": "Unowned Card", "set_name": "S", "image": "", "display_price": "2.00"}]}


def trades_page(width, name):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        # 8:30 pm on Dec 26 in New York = Dec 27 in UTC: toISOString() would say "tomorrow"
        ctx = browser.new_context(viewport={"width": width, "height": 900}, timezone_id="America/New_York", reduced_motion="reduce")
        ctx.add_init_script("""
          (() => { const real = Date; const fixed = real.parse('2026-12-27T01:30:00Z');
            class FakeDate extends real { constructor(...a) { if (a.length === 0) super(fixed); else super(...a) } static now() { return fixed } }
            window.Date = FakeDate })()""")
        page = ctx.new_page()
        api = FakeApi(logged_in=True)
        posted = []
        api.handlers.append(("GET", r"/trades", lambda _a, _b: (200, {"trades": [{"id": 1, "trade_date": "2026-12-01", "cash_amount": 0, "cash_direction": "none", "notes": "",
                                                                                   "gave_cards": [{"name": "Old", "agreed": 5, "market_now": 6}], "got_cards": [{"name": "New", "agreed": 5, "market_now": 7}],
                                                                                   "gave_market_total": 6, "got_market_total": 7, "pct_now": 10, "net_now": 1}]})))
        api.handlers.append(("GET", r"/collection", lambda _a, _b: (200, COLLECTION)))
        api.handlers.append(("GET", r"/poketrace-search/.*", lambda _a, _b: (200, RESULTS)))
        api.handlers.append(("POST", r"/save-card-poketrace/.*", lambda _a, _b: (200, {"product_id": 77})))

        def log(_a, body):
            posted.append(body)
            return 200, {"success": True, "trade_id": 5, "not_removed": []}
        api.handlers.append(("POST", r"/log-trade", log))
        page.route(f"{API_ORIGIN}/**", api.handle)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        dialogs = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        page.goto(args.site + "/trades")
        page.wait_for_selector("text=Dec 1, 2026")
        ok(page.get_by_text("Dec 1, 2026").count() == 1, f"[{name}] a plain trade date shows the same day (not Nov 30)")
        page.get_by_role("button", name="Delete").click()
        ok(any("will NOT change" in d for d in dialogs), f"[{name}] delete says plainly the collection will not change")
        page.get_by_role("button", name="Log a trade").click()
        ok(page.get_by_label("Trade date").input_value() == "2026-12-26", f"[{name}] the form's date is the local day ({page.get_by_label('Trade date').input_value()})")

        def add(side_index, term, pick):
            side = page.locator("fieldset").nth(side_index)
            side.get_by_placeholder("Search a card to add…").fill(term)
            side.locator("ul.absolute button", has_text=pick).first.click(timeout=10000)      # (the list appears after the page's own 400 ms pause)
            page.wait_for_timeout(150)
        add(0, "dup", "Dup Card")
        ok(page.get_by_test_id("copy-picker").count() == 1, f"[{name}] two copies: the owner picks which one")
        opts = page.get_by_test_id("copy-picker").locator("option").all_inner_texts()
        ok(len(opts) == 3 and "Near mint" in opts[1] and "paid $4.00" in opts[1] and "Lightly played" in opts[2], f"[{name}] each copy is described ({opts})")
        add(0, "one", "One Card")
        ok(page.get_by_text("This copy leaves your collection").count() == 1, f"[{name}] one copy: it is named")
        add(0, "unowned", "Unowned Card")
        ok(page.get_by_test_id("not-owned").count() == 1, f"[{name}] a card they do not own: says nothing will be taken out")
        add(1, "one", "One Card")
        values = page.get_by_placeholder("Value $")
        ok(values.count() == 4, f"[{name}] a value box per card")
        vb = values.nth(0).bounding_box()
        ok(vb["width"] >= 80, f"[{name}] the value box is not squeezed ({round(vb['width'])} px)")
        names_ok = all(page.get_by_text(n, exact=True).first.bounding_box()["width"] >= 60 for n in ("Dup Card", "Unowned Card"))
        ok(names_ok, f"[{name}] card names have room")
        cash = page.get_by_label("Cash amount")
        page.get_by_label("Cash involved?").select_option("paid")
        cb = cash.bounding_box()
        ok(cb["width"] >= 90, f"[{name}] the cash amount is not squeezed ({round(cb['width'])} px)")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling")
        page.screenshot(path=f"{args.out}/trades-form-{name}.png", full_page=True)

        # saving without picking a copy is stopped on the page
        dialogs.clear()
        page.get_by_role("button", name="Save trade").click()
        page.wait_for_timeout(300)
        ok(any("Pick which copy" in d for d in dialogs) and not posted, f"[{name}] saving without picking a copy is stopped")
        page.get_by_test_id("copy-picker").select_option("12")
        values.nth(0).fill("0")                    # a typed 0
        values.nth(2).fill("")                     # blank
        values.nth(3).fill("3.5")
        dialogs.clear()
        page.get_by_role("button", name="Save trade").click()
        page.wait_for_selector("text=Log a trade", state="visible")
        page.wait_for_timeout(300)
        ok(len(posted) == 1, f"[{name}] the trade was sent")
        if posted:
            b = posted[0]
            gave = {g["name"]: g for g in b["gave"]}
            ok(gave["Dup Card"]["collection_id"] == 12 and gave["Dup Card"]["agreed_value"] == 0, f"[{name}] the picked copy is sent, and a typed 0 stays 0")
            ok(gave["One Card"]["agreed_value"] is None and gave["One Card"]["collection_id"] == 13, f"[{name}] a blank value is sent as blank, with its only copy")
            ok(gave["Unowned Card"]["collection_id"] is None, f"[{name}] a card they do not own has no copy")
            ok(b["got"][0]["agreed_value"] == 3.5, f"[{name}] a typed value is sent")
            ok(b["trade_date"] == "2026-12-26", f"[{name}] the local date is sent")
        ok(not errors, f"[{name}] no page errors {errors}")
        browser.close()


def shared_page(width, name):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": width, "height": 900}, timezone_id="America/New_York", reduced_motion="reduce")
        page = ctx.new_page()
        api = FakeApi(logged_in=True)
        mine = {"shares": [
            {"id": 1, "token": "tok1", "label": "New link", "active": True, "expires_at": utc_iso(timedelta(days=7)), "created_at": utc_iso(timedelta(0)), "views": 0},
            {"id": 2, "token": "tok2", "label": "Short", "active": True, "expires_at": utc_iso(timedelta(hours=30)), "created_at": utc_iso(timedelta(0)), "views": 0},
            {"id": 3, "token": "tok3", "label": "Quiet", "active": True, "expires_at": None, "created_at": utc_iso(timedelta(0)), "views": 0},
            {"id": 4, "token": "tok4", "label": "Guests only", "active": True, "expires_at": utc_iso(timedelta(days=3)), "created_at": utc_iso(timedelta(0)), "views": 0}]}
        api.handlers.append(("GET", r"/my-shares", lambda _a, _b: (200, mine)))
        views = {"1": {"viewers": [{"username": "sam", "first_opened": utc_iso(timedelta(hours=-3)), "last_opened": utc_iso(timedelta(hours=-3)), "views": 2}], "guests": {"count": 2, "views": 5, "first_opened": None, "last_opened": None}},
                 "2": {"viewers": [], "guests": {"count": 0, "views": 0, "first_opened": None, "last_opened": None}},
                 "3": {"viewers": [], "guests": {"count": 0, "views": 0, "first_opened": None, "last_opened": None}},
                 "4": {"viewers": [], "guests": {"count": 1, "views": 1, "first_opened": None, "last_opened": None}}}
        api.handlers.append(("GET", r"/share-viewers/(\d+)", lambda _a, _b, sid: (200, views[sid])))
        page.route(f"{API_ORIGIN}/**", api.handle)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(args.site + "/shared-with-me")
        page.wait_for_selector("text=My shared links")
        body = page.inner_text("body")
        ok("6 days left" in body, f"[{name}] a new 7-day link says days, not 173 hours")
        ok("173h" not in body and "172h" not in body, f"[{name}] ... and not the time-zone number")
        ok("29h" in body or "30h" in body, f"[{name}] under 48 hours still shows hours")
        ok("No expiry" in body, f"[{name}] no expiry is said")
        who = page.get_by_role("button", name="Who has access")
        who.nth(0).click()
        page.wait_for_selector("text=sam")
        ok(page.get_by_test_id("guest-count").count() == 1 and "2 guests" in page.get_by_test_id("guest-count").inner_text(), f"[{name}] guests are counted")
        who.nth(1).click()
        page.wait_for_selector("text=Nobody has opened this link yet.")
        ok(page.get_by_text("Nobody has opened this link yet.").count() == 1, f"[{name}] nobody yet: the empty message shows")
        who.nth(3).click()
        page.wait_for_selector("text=1 guest without an account has opened this link")
        ok(page.get_by_text("Nobody has opened this link yet.").count() == 1, f"[{name}] a guest-only link is not called 'nobody'")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{name}] no sideways scrolling")
        page.screenshot(path=f"{args.out}/shared-{name}.png", full_page=True)
        ok(not errors, f"[{name}] no page errors {errors}")
        browser.close()


for w in (360, 768, 875, 1280):
    trades_page(w, str(w))
for w in (360, 1280):
    shared_page(w, str(w))
print("ALL PASSED" if not fails else f"FAILED {len(fails)}")
sys.exit(1 if fails else 0)
