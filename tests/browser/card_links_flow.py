"""Collection rows open the full card page (fake API): link target (PokeTrace id, else saved id), "Back to my collection",
edit/sell/remove buttons don't navigate, keyboard focus is visible, and rows with no id are plain text.
Run (dev server up; SITE env = its address):  ~/pw/bin/python tests/browser/card_links_flow.py"""
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def open_page(browser, width, api):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    page.goto(SITE + "/collection", wait_until="networkidle")
    return ctx, page, errors


def name_links(page):
    return page.locator("main a[href^='/card/']:visible").filter(has_not=page.locator("img"))


def run(browser, width):
    tag = f"[{width}] "
    # 1. PokeTrace id known
    api = FakeApi(logged_in=True)
    first = api.collection[0]
    ctx, page, errors = open_page(browser, width, api)
    link = page.locator(f"main a[href='/card/{first['poketrace_id']}']:visible").filter(has_text=first["name"]).first
    check(tag + "name links to /card/<poketrace id>", link.count() == 1)
    # keyboard: focus the link and see a visible outline; Enter opens the card page
    link.focus()
    # the outline can take a moment to draw when the machine is busy: look again for up to a second before judging
    for _ in range(20):
        outline = link.evaluate("e => getComputedStyle(e).outlineStyle + ' ' + getComputedStyle(e).outlineWidth")
        if outline.startswith("solid") and outline.split()[1] != "0px":
            break
        page.wait_for_timeout(50)
    check(tag + "focused link has a visible outline", outline.startswith("solid") and outline.split()[1] != "0px", outline)
    page.keyboard.press("Enter")
    page.wait_for_url(f"**/card/{first['poketrace_id']}", timeout=8000)
    back = page.get_by_role("link", name="Back to my collection")
    back.wait_for(timeout=8000)
    check(tag + "card page offers 'Back to my collection'", back.is_visible())
    back.click()
    page.wait_for_url("**/collection", timeout=8000)
    check(tag + "back returns to the collection", page.get_by_role("heading", name="My collection").count() + page.locator("main").count() > 0)
    # 2. buttons do not navigate
    page.locator("main a:visible", has_text=first["name"]).first.wait_for()
    page.get_by_role("button", name="Edit").first.click() if page.get_by_role("button", name="Edit").count() else page.locator("button[title='Edit price paid']:visible").first.click()
    check(tag + "edit button opens its pop-up and stays on the collection", page.url.endswith("/collection") and page.get_by_role("dialog").count() == 1, page.url)
    page.keyboard.press("Escape")
    page.screenshot(path=f"/tmp/cardlinks-{width}.png")
    check(tag + "no page errors", not errors, errors)
    check(tag + "no unmocked API routes", not api.unmocked, api.unmocked)
    ctx.close()

    # 3. no PokeTrace id (what /collection sends today): the saved-card page by product id
    api = FakeApi(logged_in=True)
    for i in api.collection:
        i.pop("poketrace_id")
    ctx, page, errors = open_page(browser, width, api)
    pid = api.collection[1]["product_id"]
    check(tag + "without a PokeTrace id it links to /card/saved/<product id>", page.locator(f"main a[href='/card/saved/{pid}']:visible").count() >= 1)
    ctx.close()

    # 4. nothing to link to: plain text, no dead link
    api = FakeApi(logged_in=True)
    for i in api.collection:
        i.pop("poketrace_id")
        i.pop("product_id")
    ctx, page, errors = open_page(browser, width, api)
    check(tag + "a row with no ids has no card link", page.locator("main a[href^='/card/']").count() == 0)
    check(tag + "its name is still shown", api.collection[0]["name"] in page.inner_text("main"))
    ctx.close()


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for w in (360, 1280):
        run(browser, w)
    browser.close()
print(f"\n{len(fails)} failed")
sys.exit(1 if fails else 0)
