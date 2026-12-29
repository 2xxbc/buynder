"""Cards on a friend's page and on a share link open the full card page (fake API); no id = plain text, never a dead link;
keyboard focus is visible; Back returns. Run (dev server up):  SITE=http://localhost:5199 ~/pw/bin/python tests/browser/card_links_more_flow.py"""
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402
from waits import eventually  # noqa: E402

CARDS = fixture("new-set")["cards"][:3]
fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def items(with_ids):
    out = []
    for i, c in enumerate(CARDS):
        row = {"name": c["name"], "set_name": c["set_name"], "image_url": c["image_url"], "quantity": 1, "card_condition": "NEAR_MINT",
               "current_price": c["price"], "total_value": c["price"]}
        if with_ids and i != 2:                         # the third card has no id: plain text
            row["poketrace_id"] = c["poketrace_id"]
        out.append(row)
    return out


def friend(api, body, fid):
    return 200, {"username": "bob", "total_value": 300.0, "no_price_count": 0, "items": items(True)}


def shared(api, body, token):
    return 200, {"owner_name": "alice", "expires_at": None, "generated_at": "2026-12-03T12:00:00Z", "show_paid": False,
                 "include_collection": True, "include_watchlist": False, "collection": items(True), "watchlist": [], "trades": []}


def page_for(browser, width, handlers):
    api = FakeApi(logged_in=True)
    api.handlers.extend(handlers)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    return ctx, page, errors, api


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 1280):
        for label, path, handlers in (("friend", "/friends/2", [("GET", r"/friends/(\d+)/collection", friend)]),
                                      ("share link", "/shared/" + "a" * 43, [("GET", r"/shared/(.+)", shared)])):
            tag = f"[{width} {label}] "
            ctx, page, errors, api = page_for(browser, width, handlers)
            page.goto(SITE + path, wait_until="networkidle")
            first = CARDS[0]
            link = page.locator(f"main a[href='/card/{first['poketrace_id']}']", has_text=first["name"]).first
            check(tag + "name links to the card page", eventually(lambda: link.count() == 1))
            check(tag + "the card with no id is not a link", page.locator(f"main a[href^='/card/']", has_text=CARDS[2]["name"]).count() == 0
                  and CARDS[2]["name"] in page.inner_text("main"))
            check(tag + "each card has one tab stop (picture link skipped)", page.locator("main a[href^='/card/'][tabindex='-1']").count() == 2)
            link.focus()
            # the outline is drawn with a short transition: wait until it is solid and at least 2px (still fails if it never shows)
            def outline_now():
                return link.evaluate("e => getComputedStyle(e).outlineStyle + ' ' + getComputedStyle(e).outlineWidth")

            def outline_ok():
                v = outline_now()
                return v if v.startswith("solid") and float(v.split()[1].replace("px", "")) >= 2 else None
            outline = eventually(outline_ok) or outline_now()
            check(tag + "focused link has a visible outline (solid, at least 2px)", outline_ok() is not None, outline)
            page.keyboard.press("Enter")
            page.wait_for_url(f"**/card/{first['poketrace_id']}", timeout=8000)
            page.get_by_role("button", name="Back").first.click()
            page.wait_for_url(f"**{path}", timeout=8000)
            check(tag + "Back returns to the page", True)
            check(tag + "no page errors", not errors, errors)
            ctx.close()
    browser.close()
print(f"\n{len(fails)} failed")
sys.exit(1 if fails else 0)
