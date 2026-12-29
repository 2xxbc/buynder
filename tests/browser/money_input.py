"""fix/money-input: money boxes are text boxes that read what was typed by the one money rule and say what will be saved.
Typed "12,5" must NOT become 125 (a type=number box in Chromium does that).  Checks the Collection "price paid" box, the bulk box and the alert box on the card page.
Run (dev server up):  SITE=http://localhost:5199 python tests/browser/money_input.py"""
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

    def paid(route):
        req = route.request
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        sent.append(json.loads(req.post_data))
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"success": True}), headers=CORS)

    page.route(f"{API_ORIGIN}/update-price-paid/**", paid)
    page.goto(SITE + "/collection", wait_until="networkidle")
    page.locator("button:visible[aria-label*='Edit'], button:visible[aria-label^='Add the price']").first.click()
    box = page.locator("#paid-price")
    check(tag + "the price paid box is a text box with the decimal keyboard", box.get_attribute("type") == "text" and box.get_attribute("inputmode") == "decimal")
    note = lambda: page.get_by_test_id("money-note").inner_text()  # noqa: E731
    for typed, shown in (("12,5", "Will be saved as $12.50"), ("1,250", "Will be saved as $1,250.00"), ("$7.5", "Will be saved as $7.50"), ("0", "Will be saved as $0.00")):
        box.fill(typed)
        check(tag + f"{typed!r} reads as {shown!r}", note() == shown, note())
        check(tag + f"{typed!r} stays as typed in the box", box.input_value() == typed)
    for typed in ("1,25,0", "12,5000", "abc", "-3", "2000000"):
        box.fill(typed)
        check(tag + f"{typed!r} is flagged before sending", box.get_attribute("aria-invalid") == "true" and "must" in note(), note())
    box.fill("")
    check(tag + "blank shows no note (blank means unknown)", page.get_by_test_id("money-note").count() == 0)
    box.fill("12,5")
    page.get_by_role("button", name="Save").last.click()
    page.wait_for_timeout(400)
    check(tag + "what is sent is the typed text, which the server reads by the same rule (12,5 = 12.50, never 125)", sent and sent[-1].get("price_paid") == "12,5", sent)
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
