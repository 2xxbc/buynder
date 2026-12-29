"""fix/small-1228b: Tab and Shift+Tab stay inside an open pop-up (Modal), Escape closes it and focus goes back to the button that opened it.
Run:  SITE=http://localhost:5199 python tests/browser/modal_focus_trap.py"""
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


INSIDE = "() => { const d = document.querySelector('[role=dialog]'); return !!(d && d.contains(document.activeElement)); }"
with sync_playwright() as p:
    b = p.chromium.launch()
    for w in (360, 1280):
        api = FakeApi(logged_in=True)
        ctx = b.new_context(viewport={"width": w, "height": 900}, reduced_motion="reduce")
        page = ctx.new_page()
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
        page.goto(SITE + "/collection", wait_until="networkidle")
        opener = page.get_by_role("button", name="Add cards").first
        opener.focus()
        opener.press("Enter")
        page.wait_for_selector("[role=dialog]")
        check(f"[{w}] focus starts inside", page.evaluate(INSIDE))
        ok = True
        for _ in range(25):
            page.keyboard.press("Tab")
            ok = ok and page.evaluate(INSIDE)
        check(f"[{w}] 25 Tab presses never leave the pop-up", ok)
        ok = True
        for _ in range(25):
            page.keyboard.press("Shift+Tab")
            ok = ok and page.evaluate(INSIDE)
        check(f"[{w}] 25 Shift+Tab presses never leave it", ok)
        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        check(f"[{w}] Escape closes it", page.locator("[role=dialog]").count() == 0)
        check(f"[{w}] focus is back on the button that opened it", page.evaluate("() => (document.activeElement.innerText || '').includes('Add cards')"))
        ctx.close()
    b.close()
sys.exit(1 if fails else 0)
