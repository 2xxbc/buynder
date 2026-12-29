"""Bug hunt finding 3: a double click on Add (card page) or Move (watchlist) sends ONE request, the button says it is working, and the page works again afterwards.
Run (dev server up):  SITE=http://localhost:5199 python tests/browser/double_add.py"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402
from run import PLACEHOLDER, SITE, CARD  # noqa: E402

fails = []
CORS = {"Access-Control-Allow-Origin": SITE, "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS"}


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def setup(browser, width):
    api = FakeApi(logged_in=True)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errors, sent, held = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))

    def add(route):
        req = route.request
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        sent.append(json.loads(req.post_data))
        held.append(route)

    page.route(f"{API_ORIGIN}/add-to-collection/**", add)
    return ctx, page, errors, sent, held


def release(route):
    route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True}), headers=CORS)


def run(browser, width):
    tag = f"[{width}] "
    ctx, page, errors, sent, held = setup(browser, width)
    page.goto(f"{SITE}/card/{CARD}", wait_until="networkidle")
    page.get_by_role("button", name="Add to collection").first.click()
    dlg = page.get_by_role("dialog")
    dlg.get_by_role("button", name="Add", exact=True).click()
    page.wait_for_function("[...document.querySelectorAll('[role=dialog] button')].some(b => b.innerText.includes('Adding') && b.disabled)")
    page.locator("[role=dialog] button", has_text="Adding").click(force=True)
    page.locator("[role=dialog] button", has_text="Adding").click(force=True)
    check(tag + "card page: three clicks, ONE request", len(sent) == 1, len(sent))
    release(held[0])
    page.wait_for_selector("[role=dialog]", state="detached")
    check(tag + "card page: the box closes after the answer", True)
    check(tag + "card page: no page errors", not errors, errors[:2])
    ctx.close()

    ctx, page, errors, sent, held = setup(browser, width)
    page.goto(f"{SITE}/watchlist", wait_until="networkidle")
    page.locator("button:visible", has_text="Move to collection").first.click()
    page.get_by_role("button", name="Move", exact=True).click()
    page.wait_for_function("[...document.querySelectorAll('button')].some(b => b.innerText.includes('Moving') && b.disabled)")
    page.locator("button", has_text="Moving").click(force=True)
    check(tag + "watchlist move: two clicks, ONE request", len(sent) == 1, len(sent))
    release(held[0])
    page.wait_for_selector("text=to your collection.")
    check(tag + "watchlist move: no page errors", not errors, errors[:2])
    ctx.close()


with sync_playwright() as p:
    b = p.chromium.launch()
    for w in (360, 1280):
        run(b, w)
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
