"""Bug hunt list 4: the Collection page with 2000 cards at 360 and 1280: time until the first card is on screen, how many page elements, scroll and open the sell box.
Report only (prints numbers; fails above 5 s to first card or 60000 elements).  SITE=http://localhost:5199 python tests/browser/big_collection.py"""
import copy
import os
import sys
import time

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402

fails = []
with sync_playwright() as p:
    b = p.chromium.launch()
    for width in (360, 1280):
        api = FakeApi(logged_in=True)
        base = api.collection
        api.collection = [dict(copy.deepcopy(base[i % len(base)]), collection_id=1000 + i, product_id=5000 + i, name=f"{base[i % len(base)]['name']} {i}") for i in range(int(os.environ.get("N", "2000")))]
        ctx = b.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce")
        page = ctx.new_page()
        errs = []
        page.on("pageerror", lambda e: errs.append(str(e)))
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
        t = time.perf_counter()
        page.goto(SITE + "/collection", wait_until="domcontentloaded")
        page.locator("img:visible").first.wait_for(timeout=30000)
        first = time.perf_counter() - t
        page.wait_for_load_state("networkidle")
        settled = time.perf_counter() - t
        n = page.evaluate("document.querySelectorAll('*').length")
        imgs = page.evaluate("document.querySelectorAll('img').length")
        height = page.evaluate("document.documentElement.scrollHeight")
        t = time.perf_counter()
        page.mouse.wheel(0, 40000)
        page.wait_for_timeout(300)
        scroll = time.perf_counter() - t
        t = time.perf_counter()
        page.locator("button:visible", has_text="Sell").last.scroll_into_view_if_needed()
        page.locator("button:visible", has_text="Sell").last.click()
        page.get_by_role("dialog").wait_for()
        modal = time.perf_counter() - t
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        # in-page timing: click on the last Sell button until two frames have been drawn (no Playwright waiting involved)
        inpage = page.evaluate("""() => new Promise(res => {
            const btns = [...document.querySelectorAll('button')].filter(b => b.textContent.trim() === 'Sell' && b.offsetParent !== null)
            const b = btns[btns.length - 1]; b.scrollIntoView(); const t = performance.now(); b.click()
            requestAnimationFrame(() => requestAnimationFrame(() => res(Math.round(performance.now() - t))))})""")
        page.keyboard.press("Escape")
        heap = page.evaluate("performance.memory ? Math.round(performance.memory.usedJSHeapSize/1048576) : -1")
        print(f"[{width}] first card {first:.2f}s, settled {settled:.2f}s, elements {n}, images {imgs}, page height {height}px, scroll+wait {scroll:.2f}s, open sell box {modal:.2f}s (in-page click to drawn {inpage} ms), JS heap {heap} MB, errors {errs[:1]}")
        if first > 5 or n > 60000 or errs:
            fails.append(width)
        ctx.close()
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
