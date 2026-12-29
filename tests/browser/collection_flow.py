"""Collection page interactions against the fake API: search, filters, sort, select, bulk edit, CSV export.
Run (dev server up):  ~/pw/bin/python tests/browser/collection_flow.py [--out DIR]"""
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


def names(page):
    sel = "ul.divide-y li p.font-semibold" if page.viewport_size["width"] < 1024 else "tbody tr td:nth-child(2) p.font-semibold"
    return page.locator(sel).all_inner_texts()


def run(browser, width, out):
    api = FakeApi(logged_in=True)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce", accept_downloads=True)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    page.goto(SITE + "/collection", wait_until="networkidle")
    tag = f"[{width}] "
    eventually(lambda: len(names(page)) == 5)                       # the rows can come a moment after networkidle on a busy machine
    all_names = names(page)
    check(tag + "shows all 5 cards", len(all_names) == 5, all_names)

    page.fill("#coll-search", "lugia")
    check(tag + "search narrows to Lugia", names(page) == ["Lugia"], names(page))
    check(tag + "shows the filtered count and value", "Showing 1 of 5" in page.inner_text("main") and "worth" in page.inner_text("main"))
    page.fill("#coll-search", "zzzz")
    check(tag + "empty state with a way out", page.get_by_text("No cards match.").is_visible())
    page.get_by_role("button", name="Clear filters").first.click()
    check(tag + "clear filters restores everything", eventually(lambda: len(names(page)) == 5))

    page.select_option("#coll-cond", "LIGHTLY_PLAYED")
    cards = names(page)
    check(tag + "condition filter", 0 < len(cards) < 5, cards)
    page.select_option("#coll-cond", "")

    page.select_option("#coll-sort", "name")
    n = names(page)
    check(tag + "sort by name", n == sorted(n), n)
    page.select_option("#coll-sort", "value")
    check(tag + "sort by value keeps all cards", eventually(lambda: len(names(page)) == 5))

    page.locator("input[aria-label='Select Lugia']:visible").check()
    page.locator("input[aria-label='Select Charizard']:visible").check()
    check(tag + "selection bar", page.get_by_text("2 selected").is_visible())
    with page.expect_download() as dl:
        page.get_by_role("button", name="Export selected").click()
    csv = open(dl.value.path(), encoding="utf-8-sig").read()
    check(tag + "CSV has a header and only the 2 selected", csv.startswith("Name,Set,Condition") and len(csv.splitlines()) == 3, csv[:200])

    page.get_by_role("button", name="Edit selected").click()
    page.select_option("#bulk-cond", "HEAVILY_PLAYED")
    page.fill("#bulk-paid", "5")
    page.get_by_role("button", name="Save changes").click()
    page.wait_for_selector("text=Updated 2 cards.")
    changed = [i for i in api.collection if i["name"] in ("Lugia", "Charizard")]
    check(tag + "bulk edit reached the API", all(i["card_condition"] == "HEAVILY_PLAYED" and i["price_paid"] == 5.0 for i in changed), changed)
    check(tag + "selection cleared after saving", not page.get_by_text("2 selected").is_visible())

    page.locator("input[aria-label='Select Magikarp']:visible").check()
    page.get_by_role("button", name="Edit selected").click()
    page.get_by_label("Clear the price paid (unknown)").check()
    page.get_by_role("button", name="Save changes").click()
    page.wait_for_selector("text=Updated 1 card.")
    check(tag + "clearing price paid", [i["price_paid"] for i in api.collection if i["name"] == "Magikarp"] == [None])
    page.locator("input[aria-label='Select Lugia']:visible").check()
    page.get_by_role("button", name="Edit selected").click()
    page.get_by_role("button", name="Save changes").click()
    check(tag + "empty bulk edit explains itself", page.get_by_text("Pick a condition or enter a price to change.").is_visible())
    if out:
        page.screenshot(path=os.path.join(out, f"collection_flow_{width}.png"), full_page=True)
    check(tag + "no console errors", not errors, errors[:2])
    ctx.close()


def main():
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else ""
    if out:
        os.makedirs(out, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        for w in (390, 1280):
            run(b, w, out)
        b.close()
    print(f"\n{len(fails)} failed")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
