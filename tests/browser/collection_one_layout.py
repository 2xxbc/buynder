"""fix/collection-one-layout: only the layout that is showing is drawn (table from 1024px, stacked rows below), every card once; switching on resize works;
select-all and a typed box still work, and typing in the sell box does not redraw the rows.  SITE=http://localhost:5199 python tests/browser/collection_one_layout.py"""
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402
from waits import eventually  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


with sync_playwright() as p:
    b = p.chromium.launch()
    api = FakeApi(logged_in=True)
    n = len(api.collection)
    page = b.new_context(viewport={"width": 1280, "height": 900}, reduced_motion="reduce").new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    page.goto(SITE + "/collection", wait_until="networkidle")
    sells = lambda: page.locator("button", has_text="Sell").filter(has_text="Sell").evaluate_all("els => els.filter(e => e.textContent.trim() === 'Sell').length")  # noqa: E731
    eventually(lambda: sells() == n)                                  # rows can come a moment after networkidle on a busy machine
    check("[1280] a table, no stacked list", page.locator("table").count() == 1 and page.locator("ul.divide-y").count() == 0)
    check("[1280] every card once", sells() == n, (sells(), n))
    check("[1280] one checkbox per card plus select-all", eventually(lambda: page.locator("tbody input[type=checkbox]").count() == n) and page.get_by_label("Select all shown cards").count() == 1)
    page.get_by_label("Select all shown cards").check()
    check("[1280] select all ticks every card", page.locator("tbody input[type=checkbox]:checked").count() == n)
    page.set_viewport_size({"width": 360, "height": 800})
    page.wait_for_timeout(300)
    check("[360] after resizing: stacked list, no table", page.locator("table").count() == 0 and page.locator("ul.divide-y li").count() == n)
    check("[360] every card once", sells() == n, (sells(), n))
    check("[360] the selection kept across the switch", page.locator("ul.divide-y input[type=checkbox]:checked").count() == n)
    check("[360] no sideways scrolling", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    # typing in the sell box must not redraw the rows: tag a row element, type, see that the same element is still there
    page.evaluate("document.querySelector('ul.divide-y li').dataset.keep = '1'")
    page.locator("button:visible", has_text="Sell").first.click()
    page.locator("#sell-price").fill("12,5")
    check("[360] typing in the sell box keeps the same row elements (no redraw)", page.evaluate("document.querySelector('ul.divide-y li').dataset.keep === '1'"))
    check("[360] the sell box shows its preview", "Sale price: $12.50" in page.get_by_test_id("sell-preview").inner_text())
    page.get_by_role("button", name="Cancel").click()
    page.set_viewport_size({"width": 1023, "height": 800})
    page.wait_for_timeout(200)
    check("[1023] still the stacked list", page.locator("table").count() == 0)
    page.set_viewport_size({"width": 1024, "height": 800})
    page.wait_for_timeout(200)
    check("[1024] the table", page.locator("table").count() == 1 and page.locator("ul.divide-y").count() == 0)
    check("no page errors", not errs, errs[:1])
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
