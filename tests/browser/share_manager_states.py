"""Share panel on My collection (fake API): "Loading your links…" while the list loads, an error message when it can't, and the
normal empty message after. Run (dev server up):  ~/pw/bin/python tests/browser/share_manager_states.py --site http://localhost:5199   (or SITE=...)"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def headers(route):
    return {"Access-Control-Allow-Origin": route.request.headers.get("origin", SITE), "Access-Control-Allow-Credentials": "true"}


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 1280):
        for case in ("slow", "broken"):
            api = FakeApi(logged_in=True)
            ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
            page = ctx.new_page()
            errors, held = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.route(f"{API_ORIGIN}/**", api.handle)
            page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
            page.route(f"{API_ORIGIN}/my-shares", lambda r: held.append(r) if r.request.method == "GET" else r.fallback())
            page.goto(SITE + "/collection", wait_until="networkidle")
            page.get_by_role("button", name="Share").first.click()
            tag = f"[{width} {case}] "
            page.wait_for_selector("text=Loading your links", timeout=8000)
            check(tag + "no false 'No active links yet' while loading", "No active links yet" not in page.inner_text("main"))
            while not held:
                page.wait_for_timeout(100)
            if case == "slow":
                held[0].fulfill(status=200, content_type="application/json", body=json.dumps({"shares": []}), headers=headers(held[0]))
                page.wait_for_selector("text=No active links yet", timeout=8000)
                check(tag + "loading gone, empty message shown", "Loading your links" not in page.inner_text("main"))
            else:
                held[0].fulfill(status=500, content_type="application/json", body=json.dumps({"error": "x"}), headers=headers(held[0]))
                page.wait_for_selector("text=Could not load your links", timeout=8000)
                check(tag + "an error is not shown as 'No active links yet'", "No active links yet" not in page.inner_text("main"))
            check(tag + "no page errors", not errors, errors)
            ctx.close()
    browser.close()
print(f"\n{len(fails)} failed")
sys.exit(1 if fails else 0)
