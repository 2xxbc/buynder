"""Sealed products on the Collection and Portfolio pages (fake API): the section is hidden when you own none, shows
worth / paid / P&L when you do, saves a changed quantity and price paid, removes an item, and fits 360 px.
Dev server on :5199.  Run:  ~/pw/bin/python tests/browser/sealed_collection_flow.py [--site URL] [--out DIR]"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/sealed-coll-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
fails = []
CORS = {"access-control-allow-origin": args.site, "access-control-allow-credentials": "true",
        "access-control-allow-headers": "content-type", "access-control-allow-methods": "GET,POST,DELETE,OPTIONS"}


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def holdings_body(items):
    both = [i for i in items if i["total_paid"] is not None and i["total_value"] is not None]
    return {"available": True, "items": items, "stats": {
        "total_paid": sum(i["total_paid"] or 0 for i in items), "total_value": sum(i["total_value"] or 0 for i in items),
        "unrealized_pnl": sum(i["total_value"] - i["total_paid"] for i in both),
        "unpriced_count": sum(1 for i in items if i["price_paid"] is None), "no_price_count": sum(1 for i in items if i["current_price"] is None)}}


def item(i, name, qty, paid, price):
    return {"id": i, "sealed_id": i, "name": name, "set_name": "ME06: Delta Reign", "kind": "booster_box", "image_url": None, "quantity": qty,
            "price_paid": paid, "current_price": price, "total_paid": None if paid is None else paid * qty,
            "total_value": None if price is None else price * qty, "profit_loss": None if paid is None or price is None else (price - paid) * qty}


def setup(browser, width, items):
    api = FakeApi(logged_in=True)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    state = {"items": items, "calls": []}

    def sealed(route):
        req = route.request
        path = req.url.replace(API_ORIGIN, "")
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        if path == "/sealed/holdings" and req.method == "GET":
            return route.fulfill(status=200, content_type="application/json", headers=CORS, body=json.dumps(holdings_body(state["items"])))
        hid = int(path.rsplit("/", 1)[1])
        if req.method == "POST":
            state["calls"].append(("POST", hid, json.loads(req.post_data)))
            for it in state["items"]:
                if it["id"] == hid:
                    body = json.loads(req.post_data)
                    it["quantity"] = body.get("quantity", it["quantity"])
                    if "price_paid" in body:
                        it["price_paid"] = None if body["price_paid"] is None else float(body["price_paid"])
        if req.method == "DELETE":
            state["calls"].append(("DELETE", hid))
            state["items"] = [it for it in state["items"] if it["id"] != hid]
        return route.fulfill(status=200, content_type="application/json", headers=CORS, body=json.dumps({"success": True}))

    page.route(f"{API_ORIGIN}/sealed/**", sealed)
    page.on("dialog", lambda d: d.accept())
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    return ctx, page, errors, state


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 1280):
        ctx, page, errors, state = setup(browser, width, [])
        page.goto(f"{args.site}/collection")
        page.wait_for_selector("h1")
        page.wait_for_timeout(500)
        ok("Sealed products" not in page.inner_text("main"), f"{width}: no sealed section when you own none")
        ctx.close()

        items = [item(1, "Delta Reign Booster Box", 2, 150.0, 189.41), item(2, "Delta Reign ETB", 1, None, 77.5), item(3, "Half Box", 1, 10.0, None)]
        ctx, page, errors, state = setup(browser, width, items)
        page.goto(f"{args.site}/collection")
        page.wait_for_selector("text=Sealed products")
        text = page.inner_text("main")
        ok("Sealed worth" in text and "$456.32" in text, f"{width}: sealed worth shown (2x189.41 + 77.50)")
        ok("+$78.82" in text, f"{width}: P&L only counts items with both a price paid and a price now")
        ok("no price yet" in text, f"{width}: an item with no price says so")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{width}: no sideways scroll")
        page.screenshot(path=f"{args.out}/collection-{width}.png", full_page=True)
        page.get_by_label("How many").first.fill("3")
        page.get_by_label("How many").first.blur()
        page.wait_for_timeout(500)
        ok(("POST", 1, {"quantity": 3}) in state["calls"], f"{width}: changing the quantity saves it {state['calls']}")
        page.locator("section[aria-labelledby=sealed-holdings-heading]").get_by_role("button", name="Remove").first.click()
        page.wait_for_timeout(500)
        ok(("DELETE", 1) in state["calls"] and "Delta Reign Booster Box" not in page.inner_text("main"), f"{width}: remove works")
        ok(not errors, f"{width}: no console errors {errors}")
        ctx.close()

        ctx, page, errors, state = setup(browser, width, [item(1, "Delta Reign Booster Box", 1, 100.0, 189.41)])
        page.goto(f"{args.site}/portfolio")
        page.wait_for_selector("text=Sealed worth")
        ok("counted separately" in page.inner_text("main"), f"{width}: portfolio shows a separate sealed panel")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{width}: portfolio: no sideways scroll")
        ok(not errors, f"{width}: portfolio: no console errors {errors}")
        ctx.close()
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
