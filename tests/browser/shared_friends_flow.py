"""Friends in the "Shared with me" tab, against the fake API: friends who share something are listed (and only what
they turned on), friends who share nothing are not, and a friend's card leads to their page. Dev server on :5199.
Run:  ~/pw/bin/python tests/browser/shared_friends_flow.py [--site http://localhost:5199] [--out DIR]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/shared-friends-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def run(browser, width, friends, expect_visible, expect_hidden):
    api = FakeApi(logged_in=True)
    st = api.friends_state()
    st["friends"] = friends
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)
    page.goto(f"{args.site}/shared-with-me")
    page.wait_for_selector("h1")
    page.wait_for_timeout(600)
    text = page.inner_text("main")
    for t in expect_visible:
        ok(t in text, f"{width}: shows {t!r}")
    for t in expect_hidden:
        ok(t not in text, f"{width}: does not show {t!r}")
    ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{width}: no sideways scroll")
    ok(not errors, f"{width}: no console errors {errors}")
    return ctx, page


def friend(i, name, c, w):
    return {"id": i, "username": name, "since": "2026-11-20T10:00:00", "shares_collection": c, "shares_watchlist": w}


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 1280):
        ctx, page = run(browser, width, [friend(2, "bob", True, False), friend(3, "carol", False, False), friend(4, "dave", True, True)],
                        ["Friends", "bob", "Shares collection", "dave", "Shares collection and watchlist", "View their cards"],
                        ["carol", "Nothing shared yet"])
        page.screenshot(path=f"{args.out}/friends-{width}.png", full_page=True)
        page.get_by_role("link", name="bob").click()
        page.wait_for_url("**/friends/2")
        ok(True, f"{width}: friend card opens their page")
        ctx.close()
        # nobody shares: the old empty message stays
        ctx, page = run(browser, width, [friend(3, "carol", False, False)], ["Nothing shared yet"], ["carol", "View their cards"])
        page.screenshot(path=f"{args.out}/empty-{width}.png", full_page=True)
        ctx.close()
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
