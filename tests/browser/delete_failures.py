"""Bug hunt finding 4: removing a card or deleting a trade. A row that is already gone (404): the page just refreshes, no alarm. A real failure: a clear message.
Run (dev server up):  SITE=http://localhost:5199 python tests/browser/delete_failures.py"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

fails = []
CORS = {"Access-Control-Allow-Origin": SITE, "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS"}
TRADE = {"id": 1, "trade_date": "2026-12-01", "cash_amount": 0, "cash_direction": "none", "notes": "", "gave_cards": [], "got_cards": [], "gave_market_total": 0, "got_market_total": 0}


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def run(browser, width):
    tag = f"[{width}] "
    api = FakeApi(logged_in=True)
    api.handlers.append(("GET", r"/trades", lambda _a, _b: (200, {"trades": [TRADE]})))
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errors, dialogs, mode = [], [], {"v": "gone"}
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))

    def gone(route):
        req = route.request
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        status, data = (404, {"success": False, "error": "gone"}) if mode["v"] == "gone" else (500, {"success": False, "error": "x"})
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data), headers=CORS)

    page.route(f"{API_ORIGIN}/remove-from-collection/**", gone)
    page.route(f"{API_ORIGIN}/delete-trade/**", gone)

    page.goto(SITE + "/collection", wait_until="networkidle")
    loads = lambda: sum(1 for m, p in api.calls if m == "GET" and p == "/collection")  # noqa: E731
    n = loads()
    page.locator("button:visible", has_text="Remove").first.click()
    page.wait_for_function("true")
    page.wait_for_timeout(500)
    check(tag + "card already gone: the list is loaded again", loads() == n + 1, (n, loads()))
    check(tag + "card already gone: no alarm, no message", len(dialogs) == 1 and "Could not" not in page.locator("[role=status]").inner_text(), (dialogs, page.locator("[role=status]").inner_text()))
    mode["v"] = "fail"
    page.locator("button:visible", has_text="Remove").first.click()
    page.wait_for_function("document.querySelector('[role=status]').innerText.includes('Could not remove')")
    check(tag + "real failure: a clear message", True)

    dialogs.clear()
    mode["v"] = "gone"
    page.goto(SITE + "/trades", wait_until="networkidle")
    tl = lambda: sum(1 for m, p in api.calls if m == "GET" and p == "/trades")  # noqa: E731
    n = tl()
    page.locator("button:visible", has_text="Delete").first.click()
    page.wait_for_timeout(500)
    check(tag + "trade already gone: refreshed with no alarm", tl() == n + 1 and len(dialogs) == 1, (n, tl(), dialogs))
    mode["v"] = "fail"
    dialogs.clear()
    page.locator("button:visible", has_text="Delete").first.click()
    page.wait_for_timeout(500)
    check(tag + "trade: a real failure says so", len(dialogs) == 2 and "Could not delete" in dialogs[1], dialogs)
    check(tag + "no page errors", not errors, errors[:2])
    ctx.close()


with sync_playwright() as p:
    b = p.chromium.launch()
    for w in (360, 1280):
        run(b, w)
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
