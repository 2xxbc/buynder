"""Friend requests in a real browser with two accounts, against the real app on a throwaway database: send, the number
in the menus, accept, cancel, No thanks, block and unblock, the signup username rule, 360 px and keyboard.
Needs a dev server for the branch (--site). The browser's API calls are passed on to friend_requests_server.py.
Run:  python tests/browser/friend_requests_flow.py --site http://localhost:5202 [--app-python ~/pokemarket/venv/bin/python]"""
import argparse
import http.cookiejar
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from fake_api import API_ORIGIN  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5202")
ap.add_argument("--port", type=int, default=5203)
ap.add_argument("--app-python", default=os.path.expanduser("~/pokemarket/venv/bin/python"))
ap.add_argument("--out", help="folder for screenshots")
args = ap.parse_args()
API = f"http://127.0.0.1:{args.port}"
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg, flush=True)
    if not cond:
        fails.append(msg)


class Person:
    """One browser with its own login: API calls go to the test server through this person's cookie jar."""
    def __init__(self, browser, width):
        self.jar = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce")
        self.page = self.ctx.new_page()
        self.page.route(f"{API_ORIGIN}/**", self.pass_on)
        self.page.route("https://cdn.poketrace.com/**", lambda r: r.abort())
        self.page.on("dialog", lambda d: d.accept())
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))

    def pass_on(self, route, request):
        url = urlsplit(request.url)
        cors = {"access-control-allow-origin": args.site, "access-control-allow-credentials": "true",
                "access-control-allow-headers": "Content-Type", "access-control-allow-methods": "GET, POST, DELETE, PUT, OPTIONS"}
        if request.method == "OPTIONS":
            return route.fulfill(status=200, headers=cors)
        req = urllib.request.Request(API + url.path + (f"?{url.query}" if url.query else ""), method=request.method,
                                     data=request.post_data_buffer, headers={"Content-Type": "application/json"} if request.post_data else {})
        try:
            with self.jar.open(req, timeout=20) as res:
                status, body = res.status, res.read()
        except urllib.error.HTTPError as e:
            status, body = e.code, e.read()
        route.fulfill(status=status, body=body, content_type="application/json", headers=cors)

    def log_in(self, name):
        self.page.goto(f"{args.site}/login")
        self.page.locator("input").first.fill(name)
        self.page.locator("input[type=password]").fill("pw-123456")
        self.page.locator("form button[type=submit]").click()
        self.page.wait_for_url(f"{args.site}/")

    def friends(self):
        self.page.goto(f"{args.site}/friends")
        self.page.get_by_role("heading", name="Add by username").wait_for()

    def send(self, name, expected):
        self.page.get_by_label("Their exact username").fill(name)
        self.page.get_by_label("Their exact username").press("Enter")
        expect(self.page.get_by_text(expected)).to_be_visible()

    def fits(self, where):
        extra = self.page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        ok(extra <= 0, f"no sideways scroll: {where} ({extra}px)")

    def shot(self, name):
        if args.out:
            os.makedirs(args.out, exist_ok=True)
            self.page.screenshot(path=os.path.join(args.out, name + ".png"), full_page=True)


server = subprocess.Popen([args.app_python, os.path.join(HERE, "friend_requests_server.py"), str(args.port)],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(900):
        try:
            socket.create_connection(("127.0.0.1", args.port), timeout=1).close()
            break
        except OSError:
            if server.poll() is not None:
                sys.exit("the test server stopped")
            time.sleep(0.5)
    else:
        sys.exit("the test server did not start")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ann, bo = Person(browser, 1280), Person(browser, 360)
        ann.log_in("ann")
        bo.log_in("bo")
        ann.friends()
        ann.send("nobody", "No one has that username. Check the spelling.")
        ann.send("BO", "Request sent to bo.")
        expect(ann.page.get_by_text("not accepted yet")).to_be_visible()
        ok(True, "send; unknown name message; sent list")

        bo.page.goto(f"{args.site}/portfolio")
        expect(bo.page.get_by_test_id("requests-badge")).to_contain_text("1")
        expect(bo.page.get_by_test_id("requests-badge-phone")).to_contain_text("1")
        ok(True, "the number shows on the Friends tab and on My cards (phone)")
        bo.fits("portfolio with badges")
        bo.shot("360-portfolio-badge")
        bo.friends()
        bo.fits("friends with a request")
        bo.shot("360-friends-request")
        accept = bo.page.get_by_role("button", name="Accept ann")
        for _ in range(60):
            bo.page.keyboard.press("Tab")
            if accept.evaluate("e => e === document.activeElement"):
                break
        ok(accept.evaluate("e => e === document.activeElement && getComputedStyle(e).outlineStyle !== 'none'"), "Accept is reachable by keyboard with a visible ring")
        bo.page.keyboard.press("Enter")
        expect(bo.page.get_by_role("status").filter(has_text="now friends")).to_be_focused()
        expect(bo.page.get_by_role("button", name="Remove ann")).to_be_visible()
        expect(bo.page.get_by_text("is not sharing anything yet")).to_be_visible()
        expect(bo.page.get_by_test_id("requests-badge")).to_have_count(0)
        ok(True, "accept: friends, nothing shared, number gone, focus on the message")

        # start over: remove, ask again, cancel
        bo.page.get_by_role("button", name="Remove ann").click()
        expect(bo.page.get_by_text("No friends yet")).to_be_visible()
        ann.friends()
        ann.send("bo", "Request sent to bo.")
        ann.page.get_by_role("button", name="Cancel request to bo").click()
        expect(ann.page.get_by_text("Cancelled your request to bo.")).to_be_visible()
        bo.friends()
        ok(bo.page.get_by_role("button", name="Accept ann").count() == 0, "a cancelled request is gone for the other person")

        # No thanks: the sender sees no difference
        ann.send("bo", "Request sent to bo.")
        before = ann.page.get_by_role("listitem").filter(has_text="not accepted yet").inner_text()
        bo.friends()
        bo.page.get_by_role("button", name="No thanks to ann").click()
        expect(bo.page.get_by_text("Request removed. They are not told.")).to_be_visible()
        ann.friends()
        ok(ann.page.get_by_role("listitem").filter(has_text="not accepted yet").inner_text() == before, "after No thanks the sender's list reads the same")

        # block: bo asks, ann blocks, bo asks again, then unblock
        ann.page.get_by_role("button", name="Cancel request to bo").click()
        expect(ann.page.get_by_text("Cancelled your request")).to_be_visible()
        bo.send("ann", "Request sent to ann.")
        ann.friends()
        ann.page.get_by_role("button", name="Block bo").click()
        expect(ann.page.get_by_role("button", name="Unblock bo")).to_be_visible()
        ann.shot("1280-friends-blocked")
        bo.friends()
        bo.fits("friends with a sent request")
        bo.shot("360-friends-sent")
        ann.page.get_by_role("button", name="Unblock bo").click()
        expect(ann.page.get_by_role("button", name="Unblock bo")).to_have_count(0)
        ok(ann.page.get_by_role("button", name="Accept bo").count() == 0, "block and unblock; the blocked request does not come back")
        ann.fits("friends at 1280")

        new = Person(browser, 360)
        new.page.goto(f"{args.site}/signup")
        expect(new.page.get_by_text("letters a to z, numbers, dot, dash and underscore")).to_be_visible()
        new.page.get_by_label("Username").fill("two words")
        new.page.get_by_label("Email").fill("t@x.com")
        new.page.get_by_label("Password").fill("pw-123456")
        new.page.get_by_role("button", name="Create account").click()
        expect(new.page.get_by_text("Usernames can use letters a to z")).to_be_visible()
        new.fits("signup")
        new.page.get_by_label("Username").fill("two.words")
        new.page.get_by_role("button", name="Create account").click()
        new.page.wait_for_url(f"{args.site}/")
        ok(True, "signup says the rule, refuses a space, accepts a dot")
        for p in (ann, bo, new):
            ok(not p.errors, f"no page errors {p.errors}")
        browser.close()
finally:
    server.terminate()
    server.wait(timeout=60)

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
