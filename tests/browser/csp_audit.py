"""Open every page of a production build behind deploy/Caddyfile (a throwaway Caddy) and count what the content
policy blocks. Public names (buyndermarket.com, mapped to this computer) and a home-network name are both tried,
with the camera, the photo picker, Grade check, charts, share pages, and the service worker.
The API is the fake one. Nothing here can reach the live site or the live API.
Run:  npx vite build --outDir /tmp/buynder-check --emptyOutDir   (in frontend/)
      python tests/browser/csp_audit.py --built /tmp/buynder-check"""
import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
from fake_api import FakeApi, fixture  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--built", required=True)
ap.add_argument("--port", type=int, default=5204)
ap.add_argument("--stub-port", type=int, default=5206)
ap.add_argument("--offline", action="store_true", help="also check offline mode's service worker (builds that have it)")
args = ap.parse_args()

CARD = fixture("new-set")["cards"][0]["poketrace_id"]
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
DATA_URL = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgAAACAAAB4iG8MwAAAABJRU5ErkJggg=="
PAGES = ["/", f"/card/{CARD}", "/card/saved/101", "/discovery", "/trending", "/sets", "/sets/base-set", "/sealed", "/sealed/1",
         "/weekly", "/weekly/2026-12-19", "/login", "/signup", "/forgot-password", "/reset-password?token=abc",
         "/confirm-email?token=abc", "/privacy", "/terms", "/goodbye", "/invite/" + "a" * 32, "/shared/sometoken",
         "/shared-with-me", "/friends", "/friends/2", "/portfolio", "/collection", "/watchlist", "/alerts",
         "/unsubscribe/abc", "/sold", "/trades", "/scanner", "/scanner?mode=grade", "/scan-history", "/settings", "/nothing-here"]
PUBLIC = f"http://buyndermarket.com:{args.port}"
HOME = f"http://testbox.local:{args.port}"
# The live API's names and port go to a dead address inside this browser, whatever else happens
RESOLVE = ("MAP localhost:5050 127.0.0.1:9, MAP testbox.local:5050 127.0.0.1:9, MAP api.buyndermarket.com 127.0.0.1:9, "
           "MAP testbox.local 127.0.0.1, MAP buyndermarket.com 127.0.0.1")
WATCH = """window.__blocked = [];
document.addEventListener('securitypolicyviolation', e => window.__blocked.push(e.violatedDirective + ' ' + e.blockedURI))"""
fails = []
apis = {True: FakeApi(logged_in=True), False: FakeApi(logged_in=False)}
who = {"logged_in": True}


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        fails.append(msg)


def answer(method, path, body, query):
    if path == "/grade-photo":
        return 200, {"ok": True, "side": "front", "problems": [], "annotated": DATA_URL, "marks": 0}
    return apis[who["logged_in"]].answer(method, path, body, query)


class Stub(BaseHTTPRequestHandler):
    """What Caddy proxies /api to (public names)."""
    def handle_any(self):
        url = urlsplit(self.path)
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            body = {}
        try:
            status, data = answer(self.command, unquote(url.path), body, url.query)
        except Exception:
            status, data = 500, {}
        out = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    do_GET = do_POST = do_DELETE = do_PUT = handle_any

    def log_message(self, *a):
        pass


def route_home(route, request):
    """A home-network page calls http://<same host>:5050, which is answered here without leaving the browser."""
    url = urlsplit(request.url)
    cors = {"access-control-allow-origin": HOME, "access-control-allow-credentials": "true",
            "access-control-allow-headers": "Content-Type", "access-control-allow-methods": "GET, POST, DELETE, PUT, OPTIONS"}
    status, data = 200, {}
    if request.method != "OPTIONS":
        try:
            body = json.loads(request.post_data or "{}")
        except (ValueError, UnicodeDecodeError):
            body = {}
        status, data = answer(request.method, unquote(url.path), body, url.query)
    route.fulfill(status=status, content_type="application/json", body=json.dumps(data), headers=cors)


def new_context(browser, service_workers="block", width=390):
    ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce", service_workers=service_workers)
    ctx.add_init_script(WATCH)
    ctx.route(f"http://testbox.local:5050/**", route_home)
    ctx.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    for host in ("images.pokemontcg.io", "tcgplayer-cdn.tcgplayer.com", "product-images.tcgplayer.com"):
        ctx.route(f"https://{host}/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    return ctx


def watch(page, seen):
    page.on("console", lambda m: seen.append(m.text[:200]) if "Content Security Policy" in m.text else None)
    page.on("pageerror", lambda e: seen.append("page error: " + str(e)[:200]))


def blocked(page):
    return page.evaluate("window.__blocked || []")


def sweep(browser, site, label):
    for logged_in in (True, False):
        who["logged_in"] = logged_in
        ctx = new_context(browser)
        page = ctx.new_page()
        bad = {}
        for path in PAGES:
            seen = []
            watch(page, seen)
            page.goto(site + path, wait_until="networkidle")
            page.wait_for_timeout(250)
            found = blocked(page) + [s for s in seen if "Content Security" in s]
            if found:
                bad[path] = sorted(set(found))[:4]
        ok(not bad, f"{label}, {'signed in' if logged_in else 'signed out'}: {len(PAGES)} pages, nothing blocked {bad or ''}")
        ctx.close()


def tools(browser, site, label):
    """The camera, the photo picker and Grade check."""
    who["logged_in"] = True
    ctx = new_context(browser, width=1280)
    ctx.grant_permissions(["camera"], origin=site)
    page = ctx.new_page()
    seen = []
    watch(page, seen)
    page.goto(site + "/scanner", wait_until="networkidle")
    page.get_by_role("button", name="Use camera").click()
    page.get_by_role("button", name="Snap photo").wait_for()
    page.wait_for_timeout(1200)
    page.get_by_role("button", name="Snap photo").click()
    page.get_by_alt_text("The photo you scanned").wait_for()
    ok(page.get_by_alt_text("The photo you scanned").evaluate("i => i.complete && i.naturalWidth > 0"), f"{label}: camera photo shows")
    page.locator("input[type=file]").set_input_files({"name": "a.png", "mimeType": "image/png", "buffer": PNG})
    page.wait_for_timeout(600)
    ok(page.get_by_alt_text("The photo you scanned").evaluate("i => i.complete && i.naturalWidth > 0"), f"{label}: picked photo shows")
    ok(not blocked(page), f"{label}: price scanner, nothing blocked {blocked(page)}")
    page.goto(site + "/scanner?mode=grade", wait_until="networkidle")
    page.locator("input[type=file]").set_input_files({"name": "front.png", "mimeType": "image/png", "buffer": PNG})
    page.get_by_role("button", name="Next: photo of the back").wait_for()
    page.wait_for_timeout(400)
    ok(not blocked(page) and not seen, f"{label}: Grade check photo step, nothing blocked {blocked(page)} {seen[:3]}")
    ctx.close()


def proves_it_is_enforced(browser, site):
    ctx = new_context(browser)
    page = ctx.new_page()
    page.goto(site + "/", wait_until="networkidle")
    ran = page.evaluate("""() => { const s = document.createElement('script'); s.textContent = 'window.__ran = 1';
                          document.body.appendChild(s); return window.__ran === 1 }""")
    ok(not ran and blocked(page), "the policy is really on: an injected script does not run")
    ctx.close()


def offline_and_install(browser):
    who["logged_in"] = True
    ctx = new_context(browser, service_workers="allow")
    page = ctx.new_page()
    seen = []
    watch(page, seen)
    page.goto(PUBLIC + "/", wait_until="networkidle")
    page.evaluate("navigator.serviceWorker.ready.then(() => true)")
    page.reload(wait_until="networkidle")
    ok(page.evaluate("!!navigator.serviceWorker.controller"), "the service worker installs and takes the page")
    ok(page.evaluate("fetch('/manifest.json').then(r => r.json()).then(m => m.icons.length > 0)"), "manifest loads")
    ok(not blocked(page) and not seen, f"service worker page, nothing blocked {blocked(page)} {seen[:3]}")
    if args.offline:
        worker = ctx.service_workers[0]
        for url in ("https://fonts.googleapis.com/css2?family=Manrope", "https://fonts.gstatic.com/"):
            result = worker.evaluate("u => fetch(u, {mode: 'no-cors'}).then(r => 'ok', e => 'blocked: ' + e.message)", url)
            ok(result == "ok", f"offline mode's worker may fetch {urlsplit(url).hostname} ({result})")
        ctx.set_offline(True)
        page.goto(PUBLIC + "/portfolio")
        page.wait_for_selector("header")
        ok(not blocked(page), f"with no connection the saved app opens, nothing blocked {blocked(page)}")
        ctx.set_offline(False)
    page.goto(PUBLIC + "/offline.html")
    page.get_by_role("link", name="Try again").click()
    ok(not blocked(page), "the offline page and its Try again link")
    ctx.close()


def main():
    built = os.path.abspath(args.built)
    stub = ThreadingHTTPServer(("127.0.0.1", args.stub_port), Stub)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    tmp = tempfile.mkdtemp(prefix="csp-audit-")
    with open(os.path.join(ROOT, "deploy", "Caddyfile")) as f:
        config = f.read()
    config = (config.replace(":5180 {", f":{args.port} {{").replace("/path/to/buynder/frontend/dist", built)
              .replace("127.0.0.1:5050", f"127.0.0.1:{args.stub_port}"))
    with open(os.path.join(tmp, "Caddyfile"), "w") as f:
        f.write(config)
    caddy = subprocess.Popen(["caddy", "run", "--config", os.path.join(tmp, "Caddyfile"), "--adapter", "caddyfile"],
                             env=dict(os.environ, XDG_CONFIG_HOME=tmp, XDG_DATA_HOME=tmp), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", args.port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chromium", args=[f"--host-resolver-rules={RESOLVE}", "--disable-features=HttpsUpgrades,HttpsFirstBalancedModeAutoEnable",
                                               f"--unsafely-treat-insecure-origin-as-secure={PUBLIC},{HOME}",
                                               "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
            proves_it_is_enforced(browser, PUBLIC)
            sweep(browser, PUBLIC, "public name")
            sweep(browser, HOME, "home network")
            tools(browser, PUBLIC, "public name")
            tools(browser, HOME, "home network")
            offline_and_install(browser)
            browser.close()
    finally:
        caddy.terminate()
        caddy.wait(timeout=10)
        stub.shutdown()
    print("\n%d failed" % len(fails))
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
