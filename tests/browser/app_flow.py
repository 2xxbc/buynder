"""Home-screen app checks in a real Chromium: the Get-the-app hint (iPhone steps, Android Install button, dismissed,
hidden on computers and when already installed), the Back button in the installed app, no sideways scroll, the
manifest and icons, and the service worker against a production build (offline page; nothing else stored).
Dev server for the hint tests: --site (default :5198).  Production build for the service worker test: --built DIR.
Run:  python tests/browser/app_flow.py [--site http://localhost:5199] [--built /tmp/buynder-check-pwa] [--out DIR]"""
import argparse
import functools
import http.server
import json
import os
import sys
import threading

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--built", default="/tmp/buynder-check-pwa")
ap.add_argument("--out", default="/tmp/app-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []
CARD = fixture("new-set")["cards"][0]["poketrace_id"]
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
ANDROID = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Mobile Safari/537.36"
DESKTOP = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def make(browser, ua, width=390, height=844, init=None, logged_in=False, mobile=True):
    api = FakeApi(logged_in=logged_in)
    ctx = browser.new_context(user_agent=ua, viewport={"width": width, "height": height}, has_touch=mobile, is_mobile=mobile, reduced_motion="reduce")
    if init:
        ctx.add_init_script(init)
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    hdr = {"access-control-allow-origin": args.site, "access-control-allow-credentials": "true"}
    SET = {"slug": "base-set", "name": "Base Set", "cards": 1, "printings": 1, "sealed": 0, "released": "1999-01-09"}

    def sets(route):
        body = {"total": 1, "sets": [SET]} if route.request.url.split("?")[0].endswith("/sets/list") else {"set": SET, "total": 0, "cards": [], "has_more": False}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(body), headers=hdr)
    page.route(f"{API_ORIGIN}/sets/**", sets)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    return ctx, page, errors


def hint(page):
    return page.locator("[data-testid=install-hint]")


STANDALONE = "Object.defineProperty(navigator, 'standalone', {get: () => true})"
PROMPT = """window.__prompted = 0;
window.addEventListener('load', () => setTimeout(() => {
  const e = new Event('beforeinstallprompt', {cancelable: true});
  e.prompt = () => { window.__prompted++; return Promise.resolve(); };
  e.userChoice = Promise.resolve({outcome: 'accepted'});
  window.dispatchEvent(e);
}, 200));"""

with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # ---------------------------------------------------------------- iPhone, in Safari
    ctx, page, errors = make(browser, IPHONE, 360, 740)
    page.goto(args.site + "/")
    page.wait_for_selector("[data-testid=install-hint]")
    t = hint(page).inner_text()
    ok("Share" in t and "Add to Home Screen" in t and "Add" in t, "iPhone: the hint shows the three steps")
    ok(hint(page).locator("button", has_text="Install").count() == 0, "iPhone: no Install button (Safari can't be told to install)")
    box = hint(page).bounding_box()
    ok(box["x"] >= 0 and box["x"] + box["width"] <= 360, "iPhone 360: hint fits the screen")
    ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "iPhone 360: no sideways scroll")
    page.screenshot(path=f"{args.out}/hint-iphone-360.png")
    close = hint(page).get_by_role("button", name="Dismiss")
    cb = close.bounding_box()
    ok(cb["width"] >= 40 and cb["height"] >= 40, f"the close button is a big enough tap target ({cb['width']:.0f}x{cb['height']:.0f})")
    close.click()
    ok(hint(page).count() == 0, "dismiss hides it")
    page.reload()
    page.wait_for_selector("text=Market", state="attached")
    page.wait_for_timeout(500)
    ok(hint(page).count() == 0, "dismissed: still hidden after a reload (remembered)")
    page.evaluate("localStorage.setItem('buynder-app-hint-dismissed', String(Date.now() - 61*86400000))")
    page.reload()
    page.wait_for_timeout(600)
    ok(hint(page).count() == 1, "dismissed more than 60 days ago: it may come back")
    page.goto(args.site + f"/card/{CARD}")
    page.wait_for_timeout(500)
    ok(hint(page).count() == 0, "the hint appears on the home page only")
    ok(not errors, f"iPhone: no console errors {errors}")
    ctx.close()

    # ---------------------------------------------------------------- iPhone, installed app
    ctx, page, errors = make(browser, IPHONE, 360, 740, init=STANDALONE)
    page.goto(args.site + "/")
    page.wait_for_timeout(800)
    ok(hint(page).count() == 0, "installed app: no hint")
    ok(page.get_by_test_id("app-back").count() == 0, "installed app: no Back button on a top-level page")
    page.get_by_role("button", name="Browse").click()
    page.get_by_role("menuitem", name="Sets").click()
    page.wait_for_url("**/sets")
    ok(page.get_by_test_id("app-back").count() == 0, "installed app: no Back button on /sets (a nav page)")
    page.goto(args.site + "/sets/base-set")
    page.wait_for_selector("[data-testid=app-back]")
    b = page.get_by_test_id("app-back").bounding_box()
    ok(b["width"] >= 40 and b["height"] >= 40, "installed app: a set page has a Back button of tap size")
    page.screenshot(path=f"{args.out}/standalone-set-360.png")
    # opened directly (first page of the visit): Back goes home instead of leaving the app
    page.get_by_test_id("app-back").click()
    page.wait_for_url(args.site + "/")
    # navigated: Back goes to the previous page
    page.goto(args.site + "/sets")
    page.wait_for_selector("[data-testid=set-list] li")
    page.locator("[data-testid=set-list] a").first.click()
    page.wait_for_url("**/sets/**")
    page.get_by_test_id("app-back").click()
    page.wait_for_url("**/sets")
    ok(True, "installed app: Back returns to the page before")
    page.goto(args.site + f"/card/{CARD}")
    page.wait_for_timeout(600)
    ok(page.get_by_test_id("app-back").count() == 0 and page.get_by_role("button", name="Back").count() >= 1, "installed app: a card page has its own Back (no double button)")
    page.screenshot(path=f"{args.out}/standalone-card-360.png")
    for path in ("/login", "/signup", "/sets", "/discovery", "/sealed", "/privacy", "/does-not-exist", "/sets/base-set"):
        page.goto(args.site + path)
        page.wait_for_timeout(500)
        way_back = page.get_by_test_id("app-back").count() or page.get_by_role("link", name="Back to Buynder").count() or page.locator("nav a:visible").count()
        ok(way_back > 0, f"installed app: {path} has a way back or the nav")
        ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"installed app 360: {path}: no sideways scroll")
    ok(not errors, f"installed app: no console errors {errors}")
    ctx.close()

    # ---------------------------------------------------------------- Android
    ctx, page, errors = make(browser, ANDROID, 360, 740, init=PROMPT)
    page.goto(args.site + "/")
    page.wait_for_selector("[data-testid=install-hint]")
    ok(hint(page).get_by_role("button", name="Install").count() == 1 and "Add to Home Screen" not in hint(page).inner_text(), "Android: an Install button, no iPhone steps")
    page.screenshot(path=f"{args.out}/hint-android-360.png")
    hint(page).get_by_role("button", name="Install").click()
    page.wait_for_timeout(300)
    ok(page.evaluate("window.__prompted") == 1, "Android: Install opens the browser's install prompt")
    ok(hint(page).count() == 0, "Android: the hint goes away after Install")
    ctx.close()
    ctx, page, errors = make(browser, ANDROID, 360, 740)      # Chrome never offered install (already installed / not installable)
    page.goto(args.site + "/")
    page.wait_for_timeout(800)
    ok(hint(page).count() == 0, "Android without an install offer: no hint")
    ctx.close()

    # ---------------------------------------------------------------- computer
    ctx, page, errors = make(browser, DESKTOP, 1280, 800, mobile=False, init=PROMPT)
    page.goto(args.site + "/")
    page.wait_for_timeout(900)
    ok(hint(page).count() == 0 or not hint(page).is_visible(), "computer: the hint is not shown")
    r = page.request.get(args.site + "/manifest.json")
    m = r.json()
    ok(r.ok and m["display"] == "standalone" and m["name"] == "Buynder", "manifest.json is served and valid JSON")
    ok(all(page.request.get(args.site + i["src"]).ok for i in m["icons"]) and page.request.get(args.site + "/apple-touch-icon.png").ok, "every icon is served")
    ok(page.evaluate("document.querySelector('link[rel=manifest]').getAttribute('href')") == "/manifest.json", "the page links the manifest")
    ctx.close()

    # ---------------------------------------------------------------- service worker (production build)
    if os.path.isdir(args.built):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=args.built)
        handler.log_message = lambda *a, **k: None
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 5197), handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        ctx = browser.new_context(viewport={"width": 390, "height": 800}, service_workers="allow")
        page = ctx.new_page()
        page.route(f"{API_ORIGIN}/**", FakeApi().handle)
        page.goto("http://127.0.0.1:5197/")
        page.wait_for_function("navigator.serviceWorker.controller !== null || navigator.serviceWorker.ready.then(() => true)", timeout=15000)
        page.evaluate("navigator.serviceWorker.ready")
        page.reload()
        page.wait_for_function("navigator.serviceWorker.controller !== null")
        page.wait_for_timeout(500)
        keys = page.evaluate("caches.keys()")
        entries = page.evaluate("caches.open('buynder-offline-v1').then(c => c.keys()).then(ks => ks.map(k => new URL(k.url).pathname))")
        ok(keys == ["buynder-offline-v1"] and entries == ["/offline.html"], f"service worker stores only the offline page ({keys} {entries})")
        page.evaluate(f"fetch('{API_ORIGIN}/me', {{credentials: 'include'}}).catch(() => null)")
        page.wait_for_timeout(300)
        entries2 = page.evaluate("caches.open('buynder-offline-v1').then(c => c.keys()).then(ks => ks.length)")
        ok(entries2 == 1, "API requests are not stored")
        ctx.set_offline(True)
        page.goto("http://127.0.0.1:5197/sets", wait_until="domcontentloaded")
        ok("You're offline" in page.inner_text("body"), "no network: a plain offline page is shown")
        page.screenshot(path=f"{args.out}/offline-390.png")
        ctx.set_offline(False)
        page.goto("http://127.0.0.1:5197/", wait_until="domcontentloaded")
        page.wait_for_selector("header")
        ok("offline" not in page.inner_text("body").lower()[:200], "back online: the real site loads again (nothing stale kept)")
        ctx.close()
        srv.shutdown()
    else:
        ok(False, f"no production build at {args.built} (run: npx vite build --outDir {args.built} --emptyOutDir)")
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
