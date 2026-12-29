"""Friends in the browser with the fake API: sign up through an invite link, the Friends page (make/turn off an
invite, sharing choices, remove a friend). Dev server for the branch on :5199.
Run:  ~/pw/bin/python tests/browser/friends_flow.py [--site http://localhost:5199]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
args = ap.parse_args()
TOKEN = "a" * 32
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def new_page(browser, api, width=390):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())
    return ctx, page, errors


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # a new person arrives through the link
    api = FakeApi(logged_in=False)
    ctx, page, errors = new_page(browser, api)
    page.goto(f"{args.site}/invite/{TOKEN}")
    page.wait_for_selector("text=alice invited you to Buynder")
    ok(True, "invite page names the inviter")
    page.get_by_role("link", name="Create an account").click()
    page.wait_for_url(f"**/signup?invite={TOKEN}")
    page.get_by_label("Username").fill("newbie")
    page.get_by_label("Email").fill("n@example.com")
    page.get_by_label("Password").fill("longenough1")
    page.get_by_role("button", name="Create account").click()
    page.wait_for_url("**/friends", timeout=8000)
    ok(getattr(api, "accepted", None) == TOKEN, "signing up through the link accepts the invite and lands on Friends")
    ok(not errors, f"no page errors {errors}")
    ctx.close()

    # a dead link
    ctx, page, errors = new_page(browser, FakeApi(logged_in=False))
    page.goto(f"{args.site}/invite/{'c' * 32}")
    page.wait_for_selector("text=This invite isn't valid")
    ok(True, "dead invite shows a friendly page")
    ctx.close()

    # the Friends page
    api = FakeApi(logged_in=True)
    ctx, page, errors = new_page(browser, api, 1280)
    page.goto(f"{args.site}/friends")
    page.wait_for_selector("text=Your friends")
    ok(page.get_by_text("bob").first.is_visible(), "friend list shows bob")
    page.get_by_role("button", name="Make an invite link").click()
    page.wait_for_selector("text=0 of 5 used")
    ok(True, "make an invite link")
    page.get_by_role("button", name="Turn off").first.click()
    page.wait_for_timeout(500)
    ok(any(i["state"] == "off" for i in api.friends_state()["invites"]), "turn an invite off")
    page.get_by_label("My collection").check()
    page.wait_for_timeout(300)
    ok(api.friends_state()["mine"]["share_collection"] is True, "sharing choice is saved")
    page.get_by_role("button", name="Remove bob").click()
    page.wait_for_selector("text=No friends yet")
    ok(True, "remove a friend")
    ok(not errors, f"no page errors {errors}")
    ctx.close()
    browser.close()

print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
