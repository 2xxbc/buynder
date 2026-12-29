"""fix/sell-stack: selling from a stack asks how many (starting at 1, up to what you have) and the price per card, shows the total, and says what is left.
A single card has no quantity box.  Run (dev server up):  SITE=http://localhost:5199 python tests/browser/sell_stack.py"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

fails = []
CORS = {"Access-Control-Allow-Origin": SITE, "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS"}


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def run(browser, width):
    tag = f"[{width}] "
    api = FakeApi(logged_in=True)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errors, sent = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))

    def sold(route):
        req = route.request
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        body = json.loads(req.post_data)
        sent.append(body)
        n = body["quantity"]
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True, "sold": n, "left": 2 - n}), headers=CORS)

    page.route(f"{API_ORIGIN}/mark-sold/**", sold)
    page.goto(SITE + "/collection", wait_until="networkidle")
    names = [i["name"] for i in api.collection]
    qty = [i["quantity"] for i in api.collection]
    check(tag + "the fake collection has a single card first and a stack of 2 second", qty[0] == 1 and qty[1] == 2, qty)

    page.locator("button:visible", has_text="Sell").nth(0).click()
    check(tag + "a single card: no quantity box", page.locator("#sell-qty").count() == 0)
    page.get_by_role("button", name="Cancel").click()

    page.locator("button:visible", has_text="Sell").nth(1).click()
    box = page.locator("#sell-qty")
    check(tag + "a stack asks How many did you sell, starting at 1", box.count() == 1 and box.input_value() == "1" and "you have 2" in page.locator("label[for=sell-qty]").inner_text())
    check(tag + "the price box says per card", page.locator("label[for=sell-price]").inner_text() == "Sale price per card")
    page.locator("#sell-price").fill("10")
    check(tag + "one card: the preview is the plain price", page.get_by_test_id("sell-preview").inner_text() == "Sale price: $10.00")
    box.fill("2")
    check(tag + "two cards: the total is shown", page.get_by_test_id("sell-preview").inner_text() == "2 cards at $10.00 = $20.00", page.get_by_test_id("sell-preview").inner_text())
    box.fill("3")
    page.get_by_role("button", name="Confirm sale").click()
    check(tag + "more than you have is refused on the page, nothing sent", "You have 2 of these. Enter a number from 1 to 2." in page.get_by_test_id("sell-error").inner_text() and not sent)
    for bad in ("0", "x", "1.5", ""):
        box.fill(bad)
        page.get_by_role("button", name="Confirm sale").click()
        check(tag + f"quantity {bad!r} is refused", page.get_by_test_id("sell-error").is_visible() and not sent)
    box.fill("1")
    page.get_by_role("button", name="Confirm sale").click()
    page.wait_for_selector("[role=dialog]", state="detached")
    check(tag + "selling one sends quantity 1 and the price per card", sent[-1]["quantity"] == 1 and sent[-1]["sale_price"] == 10, sent)
    check(tag + "the page says what is left", "Sold 1 of 2. 1 still in your collection, with the price you paid." in page.locator("[role=status]").inner_text(), page.locator("[role=status]").inner_text())
    page.locator("button:visible", has_text="Sell").nth(1).click()
    check(tag + "reopened: the quantity starts at 1 again", page.locator("#sell-qty").input_value() == "1")
    check(tag + "no sideways scrolling", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    check(tag + "no page errors", not errors, errors[:2])
    ctx.close()


with sync_playwright() as p:
    b = p.chromium.launch()
    for w in (360, 1280):
        run(b, w)
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
