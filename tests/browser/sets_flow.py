"""Sets tab in the browser against a fake API: the set list and its search, a set page with the Singles / Sealed choice,
every sort, "Show more cards" paging, "No price yet" last, the Back button keeping tab/sort/search, a missing set,
card and sealed links, the nav (five phone icons fit at 360 px), no sideways scroll. Dev server on :5199.
Run:  python tests/browser/sets_flow.py [--site http://localhost:5199] [--out DIR]"""
import argparse
import json
import os
import sys
from urllib.parse import parse_qs, urlparse

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/sets-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


SETS = [{"slug": "me06-delta-reign", "name": "ME06: Delta Reign", "cards": 120, "printings": 130, "sealed": 2, "sealed_slug": "me06", "released": "2026-11-06"},
        {"slug": "base-set", "name": "Base Set", "cards": 101, "printings": 101, "sealed": 0, "released": "1999-01-09"},
        {"slug": "ex-unseen-forces", "name": "EX Unseen Forces", "cards": 0, "printings": 0, "sealed": 1, "sealed_slug": "unseen-forces", "released": None}]
# 130 printings; every 5th has no price; names repeat so ties are real
CARDS = [{"id": f"c{i:03d}", "name": f"Pikachu {i}" if i % 7 == 0 else f"Card {i}", "number": f"{i:03d}/130",
          "rarity": "Common" if i % 2 else "Rare", "variant": "Normal", "image_url": "https://cdn.poketrace.com/c.png",
          "price": None if i % 5 == 0 else round(1 + (i * 37) % 90 + 0.25, 2), "sale_count": (i * 13) % 50} for i in range(1, 131)]
SEALED = [{"id": 1, "name": "Delta Reign Booster Box", "kind": "booster_box", "image_url": None, "price": 189.41, "low_data": False},
          {"id": 2, "name": "Delta Reign Tin", "kind": "tin", "image_url": None, "price": None, "low_data": True}]


def key_of(sort):
    pr = lambda c: c["price"] is None  # noqa: E731
    return {"number": lambda c: c["number"], "name": lambda c: (c["name"], c["id"]), "selling": lambda c: (-c["sale_count"], c["id"]),
            "price_high": lambda c: (pr(c), -(c["price"] or 0), c["id"]), "price_low": lambda c: (pr(c), c["price"] or 0, c["id"]),
            "best": lambda c: (0 if c["name"].lower().startswith("pik") else 1, c["number"])}[sort]


def setup(browser, width):
    api = FakeApi(logged_in=False)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    asked = []
    hdr = {"access-control-allow-origin": args.site, "access-control-allow-credentials": "true"}

    def mock(route):
        u = urlparse(route.request.url)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        asked.append(u.path + "?" + u.query)

        def j(status, body):
            route.fulfill(status=status, content_type="application/json", body=json.dumps(body), headers=hdr)
        if u.path == "/sets/list":
            words = q.get("q", "").lower().split()
            rows = [s for s in SETS if all(w in s["name"].lower() for w in words)]
            return j(200, {"total": len(rows), "sets": rows, "dated": 2})
        if u.path.startswith("/sealed/search"):
            return j(200, {"available": True, "results": SEALED if q.get("set") == "me06" else []})
        parts = u.path.split("/")
        slug = parts[2]
        row = next((s for s in SETS if s["slug"] == slug), None)
        if row is None:
            return j(404, {"error": "Set not found."})
        cards = CARDS if slug == "me06-delta-reign" else []
        words = q.get("q", "").lower().split()
        cards = [c for c in cards if all(w in (c["name"] + c["number"] + c["rarity"]).lower() for w in words)]
        cards = sorted(cards, key=key_of(q.get("sort") or ("best" if words else "number")))
        off, lim = int(q.get("offset", 0)), int(q.get("limit", 48))
        return j(200, {"set": row, "sort": q.get("sort"), "total": len(cards), "offset": off, "has_more": off + lim < len(cards), "cards": cards[off:off + lim]})
    page.route(f"{API_ORIGIN}/sets/**", mock)
    page.route(f"{API_ORIGIN}/sealed/search**", mock)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    return ctx, page, errors, asked


def no_sideways(page, width, what):
    ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{width}: {what}: no sideways scroll")


def prices(page):
    return page.eval_on_selector_all("[data-testid=singles-list] li", "els => els.map(e => e.innerText)")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 1280):
        ctx, page, errors, asked = setup(browser, width)
        page.goto(f"{args.site}/")
        # ---- nav
        if width < 768:
            nav = page.locator("nav[aria-label=Main]:visible")
            ok(nav.locator("a").count() == 4 and nav.get_by_role("button", name="Browse").count() == 1,
               f"{width}: phone pill = 4 links + the Browse menu ({nav.locator('a').count()} links)")
            box = nav.locator("> div").bounding_box()
            ok(box["x"] >= 0 and box["x"] + box["width"] <= width, f"{width}: the pill fits inside the screen ({box['x']:.0f}..{box['x'] + box['width']:.0f})")
            nav.get_by_role("button", name="Browse").click()
            menu = page.get_by_test_id("browse-menu")
            mb = menu.bounding_box()
            ok(mb["x"] >= 0 and mb["x"] + mb["width"] <= width and mb["y"] >= 0, f"{width}: the Browse menu opens fully on screen")
            menu.get_by_role("menuitem", name="Sets").click()
        else:
            page.locator("header nav").get_by_role("link", name="Sets").click()
        page.wait_for_url("**/sets")
        page.wait_for_selector("[data-testid=set-list] li")
        ok(page.locator("[data-testid=set-list] li").count() == 3, f"{width}: list shows all sets")
        txt = page.inner_text("main")
        ok("120 cards" in txt and "Released Nov 6, 2026" in txt and "Release date unknown" in txt and "No cards yet" in txt and "1 sealed product" in txt,
           f"{width}: counts, dates, 'unknown' and sealed-only set are shown")
        no_sideways(page, width, "set list")
        page.screenshot(path=f"{args.out}/sets-list-{width}.png", full_page=False)
        page.get_by_label("Search sets").fill("base")
        page.wait_for_function("location.search.includes('q=base')")
        page.wait_for_function("document.querySelectorAll('[data-testid=set-list] li').length === 1")
        ok(True, f"{width}: search narrows the list and is kept in the address")
        page.get_by_label("Search sets").fill("zzz")
        page.wait_for_selector("text=No set found")
        page.goto(f"{args.site}/sets")

        # ---- a set: Singles by default
        page.get_by_role("link", name="ME06: Delta Reign").click()
        page.wait_for_url("**/sets/me06-delta-reign")
        page.wait_for_selector("[data-testid=singles-list] li")
        ok(page.get_by_role("tab", name="Singles").get_attribute("aria-selected") == "true" and page.get_by_role("tab", name="Sealed products").count() == 1,
           f"{width}: Singles / Sealed choice, Singles first")
        ok(page.locator("[data-testid=singles-list] li").count() == 48 and "130 printings" in page.inner_text("main"), f"{width}: first page of 48 with the total")
        first = prices(page)[0]
        ok("001/130" in first, f"{width}: default order is card number ({first!r})")
        ok("Best match" not in page.inner_text("#set-sort"), f"{width}: Best match is hidden until something is typed")
        no_sideways(page, width, "set page")
        page.screenshot(path=f"{args.out}/set-singles-{width}.png", full_page=False)

        # ---- paging: show more until the end; no repeats
        for _ in range(5):
            btn = page.get_by_role("button", name="Show more cards")
            if btn.count() == 0:
                break
            btn.click()
            page.wait_for_timeout(250)
        ids = page.eval_on_selector_all("[data-testid=singles-list] a", "els => els.map(e => e.getAttribute('href'))")
        ok(len(ids) == 130 and len(set(ids)) == 130, f"{width}: 'Show more' reaches all 130 once each ({len(ids)}/{len(set(ids))})")

        # ---- sorts
        for label, value in [("Price high to low", "price_high"), ("Price low to high", "price_low"), ("Best selling", "selling"), ("Name A to Z", "name")]:
            page.select_option("#set-sort", label=label)
            page.wait_for_function(f"location.search.includes('sort={value}')")
            page.wait_for_selector("[data-testid=singles-list] li")
            if value.startswith("price"):
                page.wait_for_timeout(300)
                items = prices(page)
                ok("No price yet" not in "".join(items[:48]), f"{width}: {value}: priced cards first on page 1")
        # last page of price low: unpriced at the end
        while page.get_by_role("button", name="Show more cards").count():
            page.get_by_role("button", name="Show more cards").click()
            page.wait_for_timeout(250)
        page.select_option("#set-sort", label="Price low to high")
        page.wait_for_timeout(400)
        while page.get_by_role("button", name="Show more cards").count():
            page.get_by_role("button", name="Show more cards").click()
            page.wait_for_timeout(250)
        items = prices(page)
        nop = [("No price yet" in t) for t in items]
        ok(nop == sorted(nop) and sum(nop) == 26, f"{width}: all 26 'No price yet' cards come last in price sort")

        # ---- search -> best match
        page.select_option("#set-sort", label="Card number")
        page.get_by_label("Search this set").fill("pikachu")
        page.wait_for_function("location.search.includes('q=pikachu')")
        page.wait_for_selector("text=found")
        ok("Best match" in page.inner_text("#set-sort") and page.input_value("#set-sort") in ("best", "number"), f"{width}: search offers Best match")
        page.screenshot(path=f"{args.out}/set-search-{width}.png", full_page=True)

        # ---- Back keeps the state
        page.goto(f"{args.site}/sets/me06-delta-reign?sort=price_high&q=card")
        page.wait_for_selector("[data-testid=singles-list] li")
        page.locator("[data-testid=singles-list] a").first.click()
        page.wait_for_url("**/card/**")
        page.go_back()
        page.wait_for_selector("[data-testid=singles-list] li")
        ok("sort=price_high" in page.url and page.input_value("#set-search") == "card" and page.input_value("#set-sort") == "price_high",
           f"{width}: Back from a card keeps search and sort ({page.url})")

        # ---- sealed tab, in the address
        page.goto(f"{args.site}/sets/me06-delta-reign")
        page.get_by_role("tab", name="Sealed products").click()
        page.wait_for_selector("[data-testid=sealed-list] li")
        ok("tab=sealed" in page.url and "$189.41" in page.inner_text("main") and "No price yet" in page.inner_text("main"), f"{width}: sealed tab lists products and prices")
        page.screenshot(path=f"{args.out}/set-sealed-{width}.png", full_page=True)
        page.get_by_role("link", name="Delta Reign Booster Box").click()
        page.wait_for_url("**/sealed/1")
        page.go_back()
        page.wait_for_selector("[data-testid=sealed-list] li")
        ok("tab=sealed" in page.url, f"{width}: Back from a product returns to the Sealed tab")

        # ---- a set with sealed only, and a bad address
        page.goto(f"{args.site}/sets/ex-unseen-forces")
        page.wait_for_selector("text=No cards in this set yet")
        ok(True, f"{width}: a set with no cards says so and points to Sealed")
        page.goto(f"{args.site}/sets/not-a-set")
        page.wait_for_selector("text=couldn't find that set")
        ok(page.get_by_role("link", name="See all sets").count() == 1, f"{width}: bad set name shows a way back")
        ok(not errors, f"{width}: no console errors {errors}")
        ctx.close()
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
