"""Password reset in the browser (fake API): Forgot link on Login, the "not available yet" page, the same answer
every time, and the new-password page (rules, mismatch, bad link, success).
Run (dev server on :5199, from the repo root):  ~/pw/bin/python tests/browser/password_reset_flow.py [--site http://localhost:5199]"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/pwreset-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []
SAME = "If that email has an account, we sent a link. It works once and expires in 45 minutes."
LINK = "abc123"              # made-up reset link token
NEW_PW = "long-enough-1"     # made up, for the test


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def new_page(browser, api, width=390):
    ctx = browser.new_context(viewport={"width": width, "height": 844}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    errors, seen = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: seen.append((r.method, r.url, r.post_data if r.method == "POST" else None)))
    return ctx, page, errors, seen


def api_with(available, forgot=None, reset=None):
    api = FakeApi(logged_in=False)
    api.handlers.append(("GET", r"/password-reset/status", lambda a, b: (200, {"available": available})))
    api.handlers.append(("POST", r"/forgot-password", forgot or (lambda a, b: (200, {"message": SAME}))))
    api.handlers.append(("POST", r"/reset-password", reset or (lambda a, b: (200, {"success": True}))))
    return api


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (390, 360, 1280):
        # --- 1. Login has the link, the link works, answers are the same
        ctx, page, errors, seen = new_page(browser, api_with(True), width)
        page.goto(args.site + "/login")
        page.get_by_role("link", name="Forgot password?").click()
        page.wait_for_selector("text=Send reset link", timeout=10000)
        ok(page.url.endswith("/forgot-password"), f"[{width}] Login 'Forgot password?' leads to the forgot page")
        page.get_by_label("Email").fill("someone@example.com")
        page.get_by_role("button", name="Send reset link").click()
        page.wait_for_selector("text=If that email has an account", timeout=10000)
        ok(SAME in page.inner_text("main"), f"[{width}] the same answer is shown")
        sent = [json.loads(d) for m, u, d in seen if m == "POST" and u.endswith("/forgot-password")]
        ok(sent == [{"email": "someone@example.com"}], f"[{width}] only the email is sent")
        page.screenshot(path=f"{args.out}/forgot-sent-{width}.png")
        ok(not errors, f"[{width}] forgot: no page errors")
        ctx.close()

    # --- 2. switched off: no form, plain words
    ctx, page, errors, seen = new_page(browser, api_with(False))
    page.goto(args.site + "/forgot-password")
    page.wait_for_selector("text=isn't available yet", timeout=10000)
    ok(page.get_by_role("button", name="Send reset link").count() == 0, "not available: no form is shown")
    ok("contact the site owner" in page.inner_text("main"), "not available: says who to contact")
    page.screenshot(path=f"{args.out}/forgot-off-390.png")
    ctx.close()

    # --- 3. too many tries
    ctx, page, errors, seen = new_page(browser, api_with(True, forgot=lambda a, b: (429, {"error": "x"})))
    page.goto(args.site + "/forgot-password")
    page.get_by_label("Email").fill("a@example.com")
    page.get_by_role("button", name="Send reset link").click()
    page.wait_for_selector("text=Too many tries", timeout=10000)
    ok(True, "rate limit gives a plain message")
    ctx.close()

    # --- 4. the new-password page
    ctx, page, errors, seen = new_page(browser, api_with(True))
    page.goto(args.site + "/reset-password?token=abc123")
    page.get_by_label("New password").fill("short")
    page.get_by_label("Type it again").fill("short")
    page.get_by_role("button", name="Change password").click()
    page.wait_for_selector("text=at least 8 characters", timeout=10000)
    ok(not [1 for m, u, d in seen if u.endswith("/reset-password") and m == "POST"], "a weak password is stopped before it is sent")
    page.get_by_label("New password").fill(NEW_PW)
    page.get_by_label("Type it again").fill("different-one-1")
    page.get_by_role("button", name="Change password").click()
    page.wait_for_selector("text=don't match", timeout=10000)
    page.get_by_label("Type it again").fill(NEW_PW)
    page.get_by_role("button", name="Change password").click()
    page.wait_for_selector("text=Password changed", timeout=10000)
    body = [json.loads(d) for m, u, d in seen if m == "POST" and u.endswith("/reset-password")]
    ok(body == [{"token": LINK, "password": NEW_PW}], "token from the link and the new password are sent")
    page.screenshot(path=f"{args.out}/reset-done-390.png")
    ok(not errors, "reset: no page errors")
    ctx.close()

    ctx, page, errors, seen = new_page(browser, api_with(True, reset=lambda a, b: (400, {"error": "This link is invalid or has expired. Please ask for a new one."})))
    page.goto(args.site + "/reset-password?token=old")
    page.get_by_label("New password").fill(NEW_PW)
    page.get_by_label("Type it again").fill(NEW_PW)
    page.get_by_role("button", name="Change password").click()
    page.wait_for_selector("text=invalid or has expired", timeout=10000)
    ok(page.get_by_role("link", name="Ask for a new one").count() == 1, "a bad link offers a new one")
    ctx.close()

    ctx, page, errors, seen = new_page(browser, api_with(True))
    page.goto(args.site + "/reset-password")
    page.wait_for_selector("text=doesn't work", timeout=10000)
    ok(page.get_by_role("link", name="Ask for a new link").count() == 1, "no token: offers a new link")
    ctx.close()
    browser.close()

print(f"\n{len(fails)} failed")
sys.exit(1 if fails else 0)
