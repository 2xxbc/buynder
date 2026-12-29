"""The daily browsing limit on the pages (fake API), and the sealed tab's pages of 48.
Run (dev server for the branch on :5199):  python tests/browser/browse_limit_flow.py [--site http://localhost:5199]"""
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE, CARD  # noqa: E402

MESSAGE = "You've looked at a lot of cards from this connection today, so we've paused new price pages for now. Log in to keep browsing, or come back tomorrow."
PRICED = re.compile(r"^/(sets/[^/]+/cards|sealed/search|sealed/\d+|discovery|new-set|poketrace-search/.*|public-card/.*|card-prices/.*|weekly/(latest|\d.*))$")
MISLEADING = ("No cards in this set yet", "No sealed products for this set", "Nothing found", "Couldn't load", "couldn't load",
              "couldn't find", "first weekly article is coming", "No results found", "Product not found")
failed = 0


def check(name, ok, detail=""):
    global failed
    failed += not ok
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  {detail}"))


def answer(route, status, data):
    route.fulfill(status=status, content_type="application/json", body=json.dumps(data),
                  headers={"Access-Control-Allow-Origin": SITE, "Access-Control-Allow-Credentials": "true"})


def product(i):
    return {"id": i, "name": f"Box {i}", "set_slug": "big", "set_name": "Big Set", "kind": "box", "image_url": None, "price": 10,
            "sale_count": 20, "low_data": False}


def setup(browser, width, limited):
    api, errors = FakeApi(logged_in=False), []
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce", service_workers="block")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))

    def handle(route):
        url = urlparse(route.request.url)
        if limited and PRICED.match(url.path):
            return answer(route, 429, {"error": MESSAGE, "code": "browse_limit", "login": True})
        if url.path == "/sets/big/cards":
            return answer(route, 200, {"set": {"slug": "big", "name": "Big Set", "cards": 0, "printings": 0, "sealed": 60, "sealed_slug": "big",
                                               "released": None}, "cards": [], "total": 0, "has_more": False})
        if url.path == "/sealed/search":
            offset = int(parse_qs(url.query).get("offset", ["0"])[0])
            return answer(route, 200, {"available": True, "results": [product(i) for i in range(offset, min(offset + 48, 60))], "has_more": offset + 48 < 60})
        return api.handle(route, route.request)

    page.route(f"{API_ORIGIN}/**", handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    return ctx, page, errors


def run(browser, width):
    tag = f"[{width}] "
    for path in ("/", "/discovery", "/sets/big", "/sets/big?tab=sealed", "/sealed", "/sealed/1", "/weekly", f"/card/{CARD}"):
        ctx, page, errors = setup(browser, width, True)
        page.goto(SITE + path, wait_until="networkidle")
        notice = page.get_by_test_id("browse-limit")
        text = page.inner_text("main")
        check(tag + path + ": says why, with a Log in link", notice.is_visible() and MESSAGE in notice.inner_text()
              and notice.get_by_role("link", name="Log in").is_visible(), text[:200])
        wrong = [w for w in MISLEADING if w in text]
        check(tag + path + ": no misleading message, no page error", not wrong and not errors, (wrong, errors[:2]))
        check(tag + path + ": fits the width", page.evaluate("document.documentElement.scrollWidth") <= width)
        ctx.close()

    ctx, page, errors = setup(browser, width, False)
    page.goto(SITE + "/sets/big?tab=sealed", wait_until="networkidle")
    items = page.get_by_test_id("sealed-list").locator("li")
    check(tag + "sealed tab: first 48", items.count() == 48, items.count())
    page.get_by_role("button", name="Show more products").click()
    page.wait_for_function("document.querySelectorAll('[data-testid=sealed-list] li').length === 60")
    check(tag + "sealed tab: all 60 after Show more, button gone", page.get_by_role("button", name="Show more products").count() == 0)
    check(tag + "no notice when under the limit, no page error", page.get_by_test_id("browse-limit").count() == 0 and not errors, errors[:2])
    ctx.close()


with sync_playwright() as p:
    browser = p.chromium.launch()
    for width in (390, 1280):
        run(browser, width)
    browser.close()
print(f"\n{failed} failed")
sys.exit(1 if failed else 0)
