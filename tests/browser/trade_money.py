"""fix/trade-money: the trade log and the friend offer read every amount by the one money rule (components/salePrice.js), not number boxes with parseFloat.
1,250 is 1250, 12,5 is 12.50, 12.505 is rounded to cents (12.51) like the server does, 1,25,0 is refused with the card named and NOTHING is saved or sent.
Run (dev server up):  SITE=http://localhost:5199 python tests/browser/trade_money.py"""
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

RESULTS = {"results": [{"poketrace_id": "pt-one", "name": "One Card", "set_name": "S", "image": "", "display_price": "5.00"}]}
fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def run(browser, width):
    tag = f"[{width}] "
    api = FakeApi(logged_in=True)
    posted, saved, offers = [], [], []
    api.handlers.append(("GET", r"/poketrace-search/.*", lambda _a, _b: (200, RESULTS)))
    api.handlers.append(("POST", r"/save-card-poketrace/.*", lambda _a, _b: (saved.append(1) or (200, {"product_id": 77}))))
    api.handlers.append(("POST", r"/log-trade", lambda _a, body: (posted.append(body) or (200, {"success": True, "trade_id": 5, "not_removed": []}))))
    api.handlers.append(("POST", r"/trade-offers", lambda _a, body: (offers.append(body) or (200, {"success": True, "offer_id": 9}))))
    api.friends_state()["friends"][0]["shares_collection"] = False
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errs, dialogs = [], []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    page.goto(SITE + "/trades", wait_until="networkidle")
    page.get_by_role("button", name="Log a trade").click()
    side = page.locator("fieldset").nth(1)                      # "Cards you got"
    side.get_by_placeholder("Search a card to add…").fill("one")
    side.locator("ul.absolute button", has_text="One Card").first.click(timeout=10000)
    page.wait_for_timeout(200)
    box = page.get_by_placeholder("Value $").first
    check(tag + "the value box is a text box with the decimal keyboard", box.get_attribute("type") == "text" and box.get_attribute("inputmode") == "decimal")
    page.get_by_label("Cash involved?").select_option("received")
    cash = page.get_by_label("Cash amount")
    for typed, want_value in (("1,250", 1250), ("12,5", 12.5), ("12.505", 12.51), ("0", 0)):
        posted.clear()
        box.fill(typed)
        cash.fill("1,250.5")
        check(tag + f"the cash box shows what will be saved ({typed!r} case)", "Will be saved as $1,250.50" in page.get_by_test_id("money-note").inner_text())
        page.get_by_role("button", name="Save trade").click()
        page.wait_for_selector("text=Log a trade", state="visible")
        page.wait_for_timeout(250)
        got = posted[-1]["got"][0]["agreed_value"] if posted else None
        check(tag + f"{typed!r} is sent as {want_value}", got == want_value and posted[-1]["cash_amount"] == 1250.5, (got, posted[-1:] and posted[-1]["cash_amount"]))
        page.get_by_role("button", name="Log a trade").click()
        side = page.locator("fieldset").nth(1)
        side.get_by_placeholder("Search a card to add…").fill("one")
        side.locator("ul.absolute button", has_text="One Card").first.click(timeout=10000)
        page.wait_for_timeout(200)
        box = page.get_by_placeholder("Value $").first
        page.get_by_label("Cash involved?").select_option("received")
        cash = page.get_by_label("Cash amount")
    posted.clear(); saved.clear(); dialogs.clear()
    box.fill("1,25,0")
    check(tag + "a wrong amount turns the box red (marked invalid)", box.get_attribute("aria-invalid") == "true")
    page.get_by_role("button", name="Save trade").click()
    page.wait_for_timeout(300)
    check(tag + "a wrong amount is refused, naming the card, and nothing is saved or sent", any("One Card" in d and "must be a number" in d for d in dialogs) and not posted and not saved, (dialogs, posted, saved))
    box.fill("")
    cash.fill("1,25,0")
    page.get_by_role("button", name="Save trade").click()
    page.wait_for_timeout(300)
    check(tag + "a wrong cash amount is refused too", len(dialogs) == 2 and not posted, dialogs)
    # the friend offer form
    page.get_by_role("button", name="With a friend").click()
    page.locator("#offer-friend").select_option("2")
    want = page.locator("div.rounded-\\[20px\\]").nth(1)
    want.get_by_placeholder("Search a card to add…").fill("one")
    want.locator("ul.absolute button", has_text="One Card").first.click(timeout=10000)
    page.wait_for_timeout(200)
    obox = page.get_by_placeholder("Value $").first
    check(tag + "the offer's value box is a text box too", obox.get_attribute("type") == "text")
    obox.fill("12,5")
    page.locator("#offer-cash").select_option("paid")
    page.get_by_label("Cash amount").first.fill("1,250")
    page.get_by_role("button", name="Send offer").click()
    page.wait_for_timeout(400)
    check(tag + "the offer sends 12,5 as 12.5 and the cash 1,250 as 1250", offers and offers[-1]["want"][0]["agreed_value"] == 12.5 and offers[-1]["cash_amount"] == 1250, offers)
    check(tag + "no sideways scrolling", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    check(tag + "no page errors", not errs, errs[:1])
    ctx.close()


with sync_playwright() as p:
    b = p.chromium.launch()
    for w in (360, 1280):
        run(b, w)
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
