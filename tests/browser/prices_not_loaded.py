"""fix/card-prices-limit: a condition whose prices did not load says "Not loaded", never "No recent sales"; the loaded ones look as before.
Run (dev server up):  SITE=http://localhost:5199 python tests/browser/prices_not_loaded.py"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

CORS = {"Access-Control-Allow-Origin": SITE, "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS"}
fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


with sync_playwright() as p:
    b = p.chromium.launch()
    for width in (360, 1280):
        tag = f"[{width}] "
        api = FakeApi(logged_in=False)
        data = fixture("card-prices")
        data["condition"] = "NEAR_MINT"
        e = data["conditions"]["NEAR_MINT"]
        e.update(price=None, source=None, status=None, loaded=False, sales_30d=None, sales_30d_by_source={}, last_sale=None, history_from=None)
        data["prices"]["NEAR_MINT"] = None
        data["price"] = None
        data["sales"] = []
        page = b.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
        errs = []
        page.on("pageerror", lambda x: errs.append(str(x)))
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))

        def answer(route, request):
            if request.method == "OPTIONS":
                return route.fulfill(status=204, headers=CORS)
            route.fulfill(status=200, content_type="application/json", body=json.dumps(data), headers=CORS)

        page.route(f"{API_ORIGIN}/card-prices/**", answer)
        pid = fixture("new-set")["cards"][0]["poketrace_id"]
        page.goto(SITE + f"/card/{pid}", wait_until="networkidle")
        body = page.inner_text("body")
        check(tag + "the big price spot says Not loaded", "Not loaded" in body, body[:200])
        check(tag + "it explains and says to reload", "Not loaded yet. Reload the page in a minute" in body)
        spot = page.locator("span.text-2xl", has_text="Not loaded")
        check(tag + "the big price spot says Not loaded, not No recent sales / No price", spot.count() == 1 and page.locator("span.text-2xl", has_text="No recent sales").count() == 0)
        check(tag + "the line under it is not the 'no sales in 30 days' sentence", "No sales in the last 30 days on any site" not in body)
        check(tag + "no page errors", not errs, errs[:1])
        check(tag + "no sideways scrolling", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
        check(tag + "the other conditions still show a price", page.locator("text=/\\$\\d/").count() > 0)
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
