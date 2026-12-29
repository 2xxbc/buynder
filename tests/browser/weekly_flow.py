"""Weekly article + the Browse menu in the browser against a fake API: the article page (10 cards with price now, a week
ago, change, sales and write-up; the disclaimer), "You own this card", the archive and each edition's own address, the
page title, the home-page teaser, empty/missing states, and the menu that holds Sets, Weekly and Sealed at 360, 768 and
1280 px. Dev server on :5199.
Run:  python tests/browser/weekly_flow.py [--site http://localhost:5199] [--out DIR]"""
import argparse
import copy
import json
import os
import re
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/weekly-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
fails = []
LATEST = fixture("weekly-edition")
OLDER = copy.deepcopy(LATEST)
OLDER.update(slug="2026-12-19", week_end="2026-12-19", title="Weekly price movers: Dec 12 to Dec 19")
OLDER["gainers"], OLDER["drops"] = OLDER["gainers"][:2], OLDER["drops"][:1]


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def setup(browser, width, editions=(LATEST, OLDER), logged_in=False, own=None):
    api = FakeApi(logged_in=logged_in)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    hdr = {"access-control-allow-origin": args.site, "access-control-allow-credentials": "true"}

    def weekly(route):
        path = route.request.url.replace(API_ORIGIN, "").split("?")[0]

        def j(status, body):
            route.fulfill(status=status, content_type="application/json", body=json.dumps(body), headers=hdr)
        by = {e["slug"]: e for e in editions}
        if path == "/weekly/editions":
            return j(200, {"editions": [{"slug": e["slug"], "title": e["title"], "description": e["description"], "week_end": e["week_end"],
                                         "gainers": len(e["gainers"]), "drops": len(e["drops"])} for e in editions]})
        if path == "/weekly/latest":
            return j(200, {"edition": editions[0] if editions else None})
        slug = path.rsplit("/", 1)[1]
        return j(200, {"edition": by[slug]}) if slug in by else j(404, {"error": "Edition not found."})
    page.route(f"{API_ORIGIN}/weekly/**", weekly)
    if own:
        def coll(route):
            route.fulfill(status=200, content_type="application/json", body=json.dumps([{"collection_id": 1, "poketrace_id": own, "name": "x"}]), headers=hdr)
        page.route(f"{API_ORIGIN}/collection", coll)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    return ctx, page, errors


def no_sideways(page, width, what):
    ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{width}: {what}: no sideways scroll")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 768, 1280):
        ctx, page, errors = setup(browser, width)
        page.goto(f"{args.site}/")
        # ---- the Browse menu
        if width < 768:
            nav = page.locator("nav[aria-label=Main]:visible")
            nav.get_by_role("button", name="Browse").click()
        elif width < 1024:
            ok(page.locator("header nav").get_by_role("link", name="Weekly").is_hidden(), f"{width}: Sets/Weekly are inside the Browse menu, not crowding the bar")
            page.locator("header nav").get_by_role("button", name="Browse").click()
        else:
            ok(page.locator("header nav").get_by_role("link", name="Weekly").is_visible() and page.locator("header nav").get_by_role("link", name="Sets").is_visible(),
               f"{width}: wide screens show Sets and Weekly in the bar")
            ok(page.locator("header nav").get_by_role("button", name="Browse").is_hidden(), f"{width}: no Browse menu needed")
        if width < 1024:
            menu = page.get_by_test_id("browse-menu")
            ok(all(menu.get_by_role("menuitem", name=n).count() == 1 for n in ("Sets", "Weekly", "Sealed products")), f"{width}: the menu holds Sets, Weekly and Sealed")
            mb = menu.bounding_box()
            ok(mb["x"] >= 0 and mb["x"] + mb["width"] <= width and mb["y"] >= 0, f"{width}: the menu is fully on screen ({mb['x']:.0f}..{mb['x'] + mb['width']:.0f})")
            page.screenshot(path=f"{args.out}/browse-menu-{width}.png")
            page.keyboard.press("Escape")
            ok(page.get_by_test_id("browse-menu").count() == 0, f"{width}: Escape closes the menu")
            if width < 768:
                nav.get_by_role("button", name="Browse").click()
            else:
                page.locator("header nav").get_by_role("button", name="Browse").click()
            page.get_by_test_id("browse-menu").get_by_role("menuitem", name="Weekly").click()
        else:
            page.locator("header nav").get_by_role("link", name="Weekly").click()
        page.wait_for_url("**/weekly")
        page.wait_for_selector("[data-testid=weekly-card]")

        # ---- the article
        cards = page.locator("[data-testid=weekly-card]")
        ok(cards.count() == len(LATEST["gainers"]) + len(LATEST["drops"]) == 10, f"{width}: ten cards ({cards.count()})")
        txt = page.inner_text("main")
        first = LATEST["gainers"][0]
        ok(f"${first['price_now']:,.2f}" in txt and f"${first['price_before']:,.2f}" in txt and "A week ago" in txt and "Now" in txt and f"{abs(first['change_pct']):.1f}%" in txt,
           f"{width}: price now, a week ago and the change are shown")
        ok("Biggest gainers" in txt and "Biggest drops" in txt and "Worth checking if you own this one" in txt.replace("\n", " ") or "collection" in txt, f"{width}: both lists and the collector lines")
        ok("not financial advice" in page.get_by_test_id("weekly-disclaimer").inner_text() and "up or down" in page.get_by_test_id("weekly-disclaimer").inner_text(),
           f"{width}: the 'not financial advice' line is on the page")
        ok(page.title().startswith("Weekly price movers"), f"{width}: page title is the edition title ({page.title()!r})")
        ok(page.get_attribute("meta[name=description]", "content") == LATEST["description"], f"{width}: share description is set")
        ok(page.get_by_test_id("you-own").count() == 0, f"{width}: logged out: no 'You own this card' marks")
        no_sideways(page, width, "weekly article")
        page.screenshot(path=f"{args.out}/weekly-{width}.png", full_page=(width == 360 and False))
        link = cards.first.locator("a").first
        ok(re.search(r"/card/", link.get_attribute("href") or "") is not None, f"{width}: a card opens the card page")

        # ---- archive and own addresses
        page.get_by_role("link", name=OLDER["title"]).click()
        page.wait_for_url("**/weekly/2026-12-19")
        page.wait_for_function("document.querySelectorAll('[data-testid=weekly-card]').length === 3")
        ok(page.locator("[data-testid=weekly-card]").count() == 3 and OLDER["title"] in page.inner_text("h1"), f"{width}: an old edition is readable at its own address (fewer than 10 is fine)")
        page.go_back()
        page.wait_for_function("document.querySelectorAll('[data-testid=weekly-card]').length === 10")
        ok(page.locator("[data-testid=weekly-card]").count() == 10, f"{width}: Back returns to the latest")
        page.goto(f"{args.site}/weekly/2026-01-01")
        page.wait_for_selector("text=couldn't find that edition")
        ok(True, f"{width}: an unknown edition shows a friendly message")
        ok(not errors, f"{width}: no console errors {errors}")
        ctx.close()

        # ---- logged in: the marks
        owned_id = LATEST["gainers"][1]["id"]
        ctx, page, errors = setup(browser, width, logged_in=True, own=owned_id)
        page.goto(f"{args.site}/weekly")
        page.wait_for_selector("[data-testid=you-own]")
        ok(page.get_by_test_id("you-own").count() == 1 and "You own this card" in page.get_by_test_id("you-own").inner_text(), f"{width}: exactly the card you own is marked")
        ctx.close()

        # ---- home teaser, and nothing when there is no edition
        ctx, page, errors = setup(browser, width)
        page.goto(f"{args.site}/")
        page.wait_for_selector("[data-testid=weekly-teaser]")
        t = page.get_by_test_id("weekly-teaser").inner_text()
        ok(LATEST["gainers"][0]["name"] in t and LATEST["drops"][0]["name"] in t, f"{width}: home teaser names the biggest gain and drop")
        page.get_by_test_id("weekly-teaser").scroll_into_view_if_needed()
        page.screenshot(path=f"{args.out}/home-teaser-{width}.png")
        page.get_by_test_id("weekly-teaser").locator("a").click()
        page.wait_for_url("**/weekly/2026-12-26")
        ctx.close()
        ctx, page, errors = setup(browser, width, editions=())
        page.goto(f"{args.site}/")
        page.wait_for_timeout(800)
        ok(page.get_by_test_id("weekly-teaser").count() == 0, f"{width}: no teaser while there is no edition")
        page.goto(f"{args.site}/weekly")
        page.wait_for_selector("text=first weekly article is coming")
        ok(True, f"{width}: before the first edition the page says it is coming")
        ok(not errors, f"{width}: no console errors {errors}")
        ctx.close()
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
