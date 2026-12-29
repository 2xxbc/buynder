"""Sold rows and the Portfolio biggest gainer / loser open the full card page (fake API); no id = plain text.
Run (dev server up):  SITE=http://localhost:5199 ~/pw/bin/python tests/browser/card_links_sold_flow.py"""
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

CARDS = fixture("new-set")["cards"][:3]
fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def mover(c, pct, with_id=True):
    d = {"name": c["name"], "set_name": c["set_name"], "image_url": c["image_url"], "change_pct": pct, "current_price": c["price"]}
    if with_id:
        d["poketrace_id"] = c["poketrace_id"]
    return d


def portfolio(api, body):
    st = api.collection_get(body)[1]["stats"]
    return 200, {"binder_worth": st["total_value"], "total_paid": st["total_paid"], "unrealized_pnl": st["unrealized_pnl"], "total_sold": 25.0,
                 "realized_pnl": 15.0, "total_pnl": 20.0, "unpriced_count": 0,
                 "biggest_gainer": mover(CARDS[0], 40.0), "biggest_loser": mover(CARDS[1], -20.0, with_id=False)}


def open_page(browser, width, path, handlers=()):
    api = FakeApi(logged_in=True)
    api.handlers.extend(handlers)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    page.goto(SITE + path, wait_until="networkidle")
    return ctx, page, errors, api


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 1280):
        tag = f"[{width}] "
        ctx, page, errors, api = open_page(browser, width, "/sold")
        row = api.sold[0]
        link = page.locator(f"main a[href='/card/{row['poketrace_id']}']:visible", has_text=row["name"]).first
        check(tag + "sold row name links to the card page", link.count() == 1)
        link.focus()
        outline = link.evaluate("e => getComputedStyle(e).outlineStyle + ' ' + getComputedStyle(e).outlineWidth")
        check(tag + "sold link shows a focus outline", outline.startswith("solid") and outline.split()[1] != "0px", outline)
        page.keyboard.press("Enter")
        page.wait_for_url(f"**/card/{row['poketrace_id']}", timeout=8000)
        check(tag + "no page errors on sold", not errors, errors)
        ctx.close()

        ctx, page, errors, api = open_page(browser, width, "/portfolio", [("GET", r"/portfolio", portfolio)])
        check(tag + "biggest gainer links to its card page", page.locator(f"main a[href='/card/{CARDS[0]['poketrace_id']}']").count() >= 1)
        check(tag + "biggest loser with no id is plain text, still shown", page.locator(f"main a[href='/card/{CARDS[1]['poketrace_id']}']").count() == 0
              and CARDS[1]["name"] in page.inner_text("main"))
        check(tag + "no page errors on portfolio", not errors, errors)
        ctx.close()
    browser.close()
print(f"\n{len(fails)} failed")
sys.exit(1 if fails else 0)
