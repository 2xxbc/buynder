"""Sealed products in the browser against a fake API: search list and filter, product page with chart, adding to the
collection (logged in), the logged-out prompt, and the "not ready" / not found states. Dev server on :5199.
Run:  ~/pw/bin/python tests/browser/sealed_flow.py [--site http://localhost:5199] [--out DIR]"""
import argparse
import json
import os
import sys
from datetime import date, timedelta

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/sealed-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def prod(i, name, price, kind="booster_box", sales=50, img="https://cdn.poketrace.com/box.png"):
    return {"id": i, "name": name, "set_slug": "me06", "set_name": "ME06: Delta Reign", "kind": kind, "image_url": img, "price": price,
            "avg7d": price, "avg30d": price, "sale_count": sales, "low_data": sales < 10, "price_source": "tcgplayer" if price else None}


PRODUCTS = [prod(1, "Delta Reign Booster Box", 189.41), prod(2, "Delta Reign Elite Trainer Box with a very long name that must wrap nicely on a phone", 77.5, "elite_trainer_box", 5),
            prod(3, "Delta Reign Half Booster Box", None, "half_booster_box", 0, img=None)]
HIST = [{"day": (date.today() - timedelta(days=d)).isoformat(), "price": 180 + (d % 7)} for d in range(60, -1, -1)]


def setup(browser, width, available=True, logged_in=True):
    api = FakeApi(logged_in=logged_in)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    posted = []

    def sealed(route):
        req = route.request
        path = req.url.replace(API_ORIGIN, "")
        j = lambda status, body: route.fulfill(status=status, content_type="application/json", body=json.dumps(body),  # noqa: E731
                                               headers={"access-control-allow-origin": args.site, "access-control-allow-credentials": "true"})
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers={"access-control-allow-origin": args.site, "access-control-allow-credentials": "true",
                                                      "access-control-allow-headers": "content-type", "access-control-allow-methods": "GET,POST,OPTIONS"})
        if path.startswith("/sealed/search"):
            if not available:
                return j(200, {"available": False, "results": []})
            res = [p for p in PRODUCTS if "kind=tin" not in path] if "kind=tin" not in path else []
            return j(200, {"available": True, "results": res})
        if path == "/sealed/holdings" and req.method == "POST":
            posted.append(json.loads(req.post_data))
            return j(200, {"success": True, "id": 1})
        if path.startswith("/sealed/99"):
            return j(404, {"error": "Product not found."})
        if path.startswith("/sealed/"):
            return j(200, {"available": True, "product": dict(PRODUCTS[0], change7d_pct=2.5, change30d_pct=-1.2), "history": HIST})
        return route.fallback()

    page.route(f"{API_ORIGIN}/sealed/**", sealed)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    return ctx, page, errors, posted


def no_sideways(page, width, what):
    ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{width}: {what}: no sideways scroll")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 1280):
        ctx, page, errors, posted = setup(browser, width)
        page.goto(f"{args.site}/sealed")
        page.wait_for_selector("text=Delta Reign Booster Box")
        text = page.inner_text("main")
        ok("$189.41" in text and "No price yet" in text and "Low data" in text, f"{width}: list shows prices, 'No price yet' and 'Low data'")
        no_sideways(page, width, "list")
        page.screenshot(path=f"{args.out}/list-{width}.png", full_page=True)
        page.get_by_role("button", name="Tin").click()
        page.wait_for_selector("text=Nothing found")
        ok(True, f"{width}: a filter with no results shows the friendly message")
        page.get_by_role("button", name="All").click()
        page.get_by_role("link", name="Delta Reign Booster Box", exact=False).first.click()
        page.wait_for_url("**/sealed/1")
        page.wait_for_selector("canvas")
        ok("$189.41" in page.inner_text("main") and "7 days" in page.inner_text("main"), f"{width}: product page shows price and changes")
        no_sideways(page, width, "product")
        page.get_by_label("How many").fill("2")
        page.get_by_label("Paid each").fill("150")
        page.get_by_role("button", name="Add to collection").click()
        page.wait_for_selector("text=Added to your collection.")
        ok(posted and posted[0] == {"sealed_id": 1, "quantity": 2, "price_paid": "150"}, f"{width}: add sends the right body {posted}")
        page.screenshot(path=f"{args.out}/product-{width}.png", full_page=True)
        ok(not errors, f"{width}: no console errors {errors}")
        ctx.close()

        ctx, page, errors, _ = setup(browser, width, logged_in=False)
        page.goto(f"{args.site}/sealed/1")
        page.wait_for_selector("text=to add this to your collection")
        ok(page.locator("main").get_by_role("link", name="Log in").count() == 1, f"{width}: logged-out visitors get a login prompt, not a form")
        ctx.close()

        ctx, page, errors, _ = setup(browser, width, available=False)
        page.goto(f"{args.site}/sealed")
        page.wait_for_selector("text=aren't ready yet")
        ok(True, f"{width}: 'not ready' state before the data is loaded")
        page.goto(f"{args.site}/sealed/99")
        page.wait_for_selector("text=Product not found")
        ok(True, f"{width}: unknown product shows the friendly page")
        ok(not errors, f"{width}: no console errors {errors}")
        ctx.close()
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
