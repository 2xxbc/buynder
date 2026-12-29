"""Share links in the browser against the fake API: a guest opens a live link, it refreshes by itself after a minute,
a dead link shows the friendly page, and the owner creates a link with limits. Dev server for the branch on :5199.
Run:  ~/pw/bin/python tests/browser/share_flow.py [--site http://localhost:5199] [--out DIR]"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/share-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
CARDS = fixture("new-set")["cards"][:3]
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def shared(api, body, token):
    api.shared_calls = getattr(api, "shared_calls", []) + [token]
    if token.startswith("dead"):
        return 404, {"inactive": True, "error": "This link is no longer active."}
    n = len(api.shared_calls)
    items = [{"name": c["name"], "set_name": c["set_name"], "image_url": c["image_url"], "quantity": 1, "card_condition": "NEAR_MINT",
              "current_price": c["price"] + n, "poketrace_id": c["poketrace_id"]} for c in CARDS]
    return 200, {"owner_name": "alice", "expires_at": None, "generated_at": f"2026-12-03T12:0{n}:00Z", "show_paid": False,
                 "include_collection": True, "include_watchlist": True, "collection": items,
                 "watchlist": [{"name": "Pikachu", "set_name": "Base", "image_url": "", "poketrace_id": "p", "latest_price": 4.5}], "trades": []}


def new_page(browser, api, width):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    return ctx, page, errors


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (390, 1280):
        # guest (logged out) opens a live link
        api = FakeApi(logged_in=False)
        api.handlers.append(("GET", r"/shared/([\w-]+)", shared))
        ctx, page, errors = new_page(browser, api, width)
        page.clock.install()
        page.goto(f"{args.site}/shared/{'a' * 43}")
        page.wait_for_selector("text=alice's collection and watchlist")
        ok(True, f"{width}: guest sees the shared page without logging in")
        ok("Last updated" in page.inner_text("main") and "Watchlist" in page.inner_text("main"), f"{width}: last-updated time and watchlist shown")
        first = page.inner_text("main")
        page.screenshot(path=f"{args.out}/shared-{width}.png", full_page=True)
        page.clock.run_for(61000)
        page.wait_for_timeout(500)
        ok(len(api.shared_calls) >= 2 and page.inner_text("main") != first, f"{width}: refreshes by itself after a minute")
        ok(not errors, f"{width}: no console errors {errors}")
        ctx.close()

        # dead link
        ctx, page, errors = new_page(browser, api, width)
        page.goto(f"{args.site}/shared/dead{'x' * 40}")
        page.wait_for_selector("text=This link is no longer active")
        ok(True, f"{width}: dead link shows the friendly page")
        page.screenshot(path=f"{args.out}/inactive-{width}.png")
        ctx.close()

    # owner creates a link with limits
    api = FakeApi(logged_in=True)
    sent = {}

    def create(api_, body):
        sent.update(body)
        return 200, {"success": True, "token": "t" * 43}
    api.handlers.append(("POST", r"/create-share", create))
    ctx, page, errors = new_page(browser, api, 1280)
    page.goto(f"{args.site}/collection")
    page.get_by_role("button", name="Share").click()
    page.get_by_label("Stops working after").select_option("custom")
    page.get_by_label("Number of days").fill("10")
    page.get_by_label("Limit how many different people can open it").check()
    page.get_by_label("Maximum number of different viewers").fill("3")
    page.get_by_label("My watchlist").check()
    page.screenshot(path=f"{args.out}/manager-1280.png")
    page.get_by_role("button", name="Create link").click()
    page.wait_for_timeout(500)
    ok(sent.get("expires") == "custom" and sent.get("days") == 10 and sent.get("max_viewers") == 3 and sent.get("include_watchlist") is True
       and sent.get("show_paid") is False, f"owner form sends the chosen limits {sent}")
    ok(not errors, f"owner: no console errors {errors}")
    ctx.close()
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
