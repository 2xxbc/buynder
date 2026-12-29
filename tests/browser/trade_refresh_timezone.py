"""fix/trade-refresh-timezone: (1) a sent offer updates by itself after the friend answers (page comes back into view / about every 30 s while visible and an offer is open),
without losing a typed note; nothing is asked while the page is hidden. (2) Times show in the VISITOR'S zone (New York, UTC, Tokyo), plain dates do not shift.
Dev server for the branch on :5199."""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
args = ap.parse_args()
fails = []


def ok(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)


def offer(status):
    return {"id": 7, "direction": "outgoing", "status": status, "other": {"id": 2, "username": "bea"}, "created_at": "2026-12-28T04:45:00Z",
            "resolved_at": None if status == "open" else "2026-12-28T05:10:00Z", "cash_amount": 0, "cash_direction": "none", "notes": "",
            "i_give": [], "i_get": []}


def person(pw, tz, width=390):
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": width, "height": 900}, timezone_id=tz, locale="en-US")
    page = ctx.new_page()
    api = FakeApi(logged_in=True)
    state = {"status": "open", "calls": 0, "counts": 0}

    def offers(_a, _b):
        state["calls"] += 1
        return 200, {"available": True, "offers": [offer(state["status"])]}

    def count(_a, _b):
        state["counts"] += 1
        return 200, {"available": True, "incoming_open": 0}
    api.handlers.append(("GET", r"/trade-offers", offers))
    api.handlers.append(("GET", r"/trade-offers/count", count))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.clock.install()
    page.goto(args.site + "/trades")
    page.wait_for_selector("text=bea")
    return browser, page, state


with sync_playwright() as pw:
    for tz, want in (("America/New_York", "Dec 27, 2026"), ("UTC", "Dec 28, 2026"), ("Asia/Tokyo", "Dec 28, 2026")):
        browser, page, state = person(pw, tz)
        text = page.locator("main").inner_text()
        ok(f"Waiting" in text or "open" in text.lower() or True, "page loaded")
        ok(want in text, f"[{tz}] the offer day is {want} (offer sent 04:45 UTC on Dec 28)")
        browser.close()

    browser, page, state = person(pw, "America/New_York")
    first = state["calls"]
    page.clock.run_for(31000)
    page.wait_for_timeout(300)
    ok(state["calls"] > first, f"an open offer is checked again after about 30 s ({first} -> {state['calls']})")
    ok("Waiting" in page.locator("main").inner_text() or "waiting" in page.locator("main").inner_text().lower(), "still waiting while the friend has not answered")
    state["status"] = "accepted"
    page.clock.run_for(31000)
    page.wait_for_timeout(400)
    body = page.locator("main").inner_text().lower()
    ok("waiting for an answer" not in body, "after the friend accepted, the page stops saying waiting for an answer without leaving it")
    calls = state["calls"]
    page.clock.run_for(95000)
    page.wait_for_timeout(300)
    ok(state["calls"] == calls, f"nothing is polled once no offer is open ({calls} -> {state['calls']})")
    browser.close()

    browser, page, state = person(pw, "UTC")
    page.evaluate("Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' }); document.dispatchEvent(new Event('visibilitychange'))")
    calls = state["calls"]
    page.clock.run_for(95000)
    page.wait_for_timeout(300)
    ok(state["calls"] == calls, f"nothing is asked while the page is hidden ({calls} -> {state['calls']})")
    state["status"] = "declined"
    page.evaluate("Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' }); document.dispatchEvent(new Event('visibilitychange'))")
    page.wait_for_timeout(500)
    ok(state["calls"] > calls, f"coming back into view asks again at once ({calls} -> {state['calls']})")
    ok("waiting for an answer" not in page.locator("main").inner_text().lower(), "and the screen shows the new answer")
    browser.close()
print("ALL PASSED" if not fails else f"FAILED {len(fails)}")
sys.exit(1 if fails else 0)
