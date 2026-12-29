"""Mark as sold (bug hunt finding 2): the price must be a number (a comma is a decimal sign), blank is asked for and never turned into 0, the server's reason is shown in the box,
the box stays open with the typed text on any failure, the button is locked while saving (one request for a double click), an already-sold card just refreshes.
Run (dev server up):  SITE=http://localhost:5199 python tests/browser/sell_flow.py"""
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
    api = FakeApi(logged_in=True)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errors, sent, held = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    mode = {"v": "ok"}

    def sold(route):
        req = route.request
        if req.method == "OPTIONS":
            return route.fulfill(status=204, headers=CORS)
        sent.append(json.loads(req.post_data))
        if mode["v"] == "hold":
            held.append(route)
            return
        answers = {"ok": (200, {"success": True}), "error": (500, {"success": False, "error": "Something went wrong. Please try again."}),
                   "gone": (404, {"success": False, "error": "That card is not in your collection any more. Refresh the page."}),
                   "refused": (400, {"success": False, "error": "Sale price must be between $0 and $1,000,000"})}
        status, data = answers[mode["v"]]
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data), headers=CORS)

    page.route(f"{API_ORIGIN}/mark-sold/**", sold)
    page.goto(SITE + "/collection", wait_until="networkidle")
    tag = f"[{width}] "
    page.locator("button:visible", has_text="Sell").first.click()
    box = page.get_by_role("dialog")
    price = page.locator("#sell-price")
    confirm = page.get_by_role("button", name="Confirm sale")
    err = page.get_by_test_id("sell-error")

    confirm.click()
    check(tag + "blank price is asked for, not sold for $0", "Enter the price" in err.inner_text() and not sent, sent)
    price.fill("abc")
    confirm.click()
    check(tag + "text is refused on the page", "must be a number" in err.inner_text() and not sent)
    price.fill("-5")
    confirm.click()
    check(tag + "a negative price is refused on the page", err.is_visible() and not sent)
    price.fill("1,250")
    check(tag + "the amount that will be saved is shown while typing: $1,250.00", page.get_by_test_id("sell-preview").inner_text() == "Sale price: $1,250.00", page.get_by_test_id("sell-preview").inner_text())
    price.fill("1,25,0")
    check(tag + "a number split the wrong way shows no amount", page.get_by_test_id("sell-preview").count() == 0)
    price.fill("12,5")
    check(tag + "12,5 is read as the decimal sign: $12.50", page.get_by_test_id("sell-preview").inner_text() == "Sale price: $12.50")
    page.locator("#sell-notes").fill("sold at the show")
    mode["v"] = "error"
    confirm.click()
    page.wait_for_function("document.querySelector('[data-testid=sell-error]')?.innerText.includes('Something went wrong')")
    check(tag + "a comma is a decimal sign: 12.5 was sent", sent and sent[-1]["sale_price"] == 12.5, sent)
    check(tag + "on a server error the box stays open with the typed text", price.input_value() == "12,5" and page.locator("#sell-notes").input_value() == "sold at the show" and confirm.is_enabled())
    mode["v"] = "refused"
    confirm.click()
    page.wait_for_function("document.querySelector('[data-testid=sell-error]')?.innerText.includes('between $0')")
    check(tag + "the server's own reason is shown in the box", "between $0 and $1,000,000" in err.inner_text())

    mode["v"] = "hold"
    n = len(sent)
    confirm.click()
    page.wait_for_function("[...document.querySelectorAll('button')].some(b => b.innerText.includes('Saving') && b.disabled)")
    page.locator("button", has_text="Saving").click(force=True)
    check(tag + "while saving the button is locked: one request for two clicks", len(sent) == n + 1, len(sent) - n)
    held[0].fulfill(status=500, content_type="application/json", body=json.dumps({"success": False, "error": "Something went wrong. Please try again."}), headers=CORS)
    page.wait_for_function("[...document.querySelectorAll('button')].some(b => b.innerText.includes('Confirm sale') && !b.disabled)")
    check(tag + "after a failure the button works again and the text is still there", price.input_value() == "12,5")

    mode["v"] = "gone"
    confirm.click()
    page.wait_for_selector("[role=dialog]", state="detached")
    check(tag + "a card that is already gone: the box closes and the page refreshes, no alarm", box.count() == 0 and not page.get_by_test_id("sell-error").count())
    check(tag + "... and one line says no sale was recorded", "no sale was recorded" in page.locator("[role=status]").inner_text(), page.locator("[role=status]").inner_text())

    page.locator("button:visible", has_text="Sell").first.click()
    check(tag + "reopened: empty box, no old error", page.locator("#sell-price").input_value() == "" and page.get_by_test_id("sell-error").count() == 0)
    page.locator("#sell-price").fill("30")
    mode["v"] = "ok"
    page.get_by_role("button", name="Confirm sale").click()
    page.wait_for_selector("[role=dialog]", state="detached")
    check(tag + "a good sale closes the box", sent[-1]["sale_price"] == 30)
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
