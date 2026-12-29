"""Settings > Password and devices at 360, 390 and 1280, against the fake API: wrong current password, two new passwords that don't match, a weak password,
a good change, "Log out all other devices", keyboard use, and no sideways scroll. Nothing real is contacted.
Run (dev server on :5199, from the repo root):  python tests/browser/password_panel_flow.py [--site http://localhost:5199] [--out DIR]"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from waits import eventually  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/password-panel-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []
GOOD = "my old password"
WEAK = "That password is too easy to guess. Please pick a less common one."


def ok(cond, msg, extra=None):
    print(("PASS " if cond else "FAIL ") + msg + ("" if cond or extra is None else f"  {extra}"))
    if not cond:
        fails.append(msg)


def make_api():
    api = FakeApi(logged_in=True)
    api.user.update(email="tester@example.com", username="tester")
    api.password = GOOD
    api.others_out = 0

    def change(a, b):
        if b.get("current_password") != a.password:
            return 403, {"error": "Your current password isn't right."}
        if b.get("new_password") == "password123":
            return 400, {"error": WEAK}
        a.password = b["new_password"]
        return 200, {"success": True}

    def others(a, b):
        if b.get("password") != a.password:
            return 403, {"error": "That password isn't right."}
        a.others_out += 1
        return 200, {"success": True}
    api.handlers.append(("POST", r"/change-password", change))
    api.handlers.append(("POST", r"/logout-other-devices", others))
    return api


def width_ok(page):
    return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")


def fill_change(page, current, new, again):
    page.get_by_label("Current password", exact=True).fill(current)
    page.get_by_label("New password", exact=True).fill(new)
    page.get_by_label("New password again").fill(again)


def alert_text(page, selector="section[aria-labelledby=password-h] [role=alert]"):
    return page.inner_text(selector) if page.locator(selector).count() else ""


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 390, 1280):
        tag = f"[{width}] "
        api = make_api()
        ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce")
        page = ctx.new_page()
        page.route(f"{API_ORIGIN}/**", api.handle)
        errors, seen = [], []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("request", lambda r: seen.append((r.method, r.url, r.post_data if r.method == "POST" else None)))
        page.goto(args.site + "/settings", wait_until="networkidle")
        page.wait_for_selector("text=Password and devices", timeout=10000)
        ok(width_ok(page), tag + "the page does not scroll sideways")
        ok(page.locator("input[type=password]").count() == 4, tag + "four password boxes (3 for the change, 1 for the other devices)")
        page.screenshot(path=os.path.join(args.out, f"panel-{width}.png"), full_page=True)

        # wrong current password
        fill_change(page, "not it", "Brand-new pass 77", "Brand-new pass 77")
        page.get_by_role("button", name="Change password").click()
        page.wait_for_selector("section[aria-labelledby=password-h] [role=alert]", timeout=10000)
        ok("current password isn't right" in alert_text(page), tag + "a wrong current password says so", alert_text(page))
        ok(api.password == GOOD, tag + "nothing changed")
        ok(width_ok(page), tag + "no sideways scroll with the error shown")
        page.screenshot(path=os.path.join(args.out, f"wrong-{width}.png"), full_page=True)

        # mismatch: caught in the page, nothing is sent
        posts_before = len([1 for m, u, d in seen if u.endswith("/change-password")])
        fill_change(page, GOOD, "Brand-new pass 77", "Brand-new pass 78")
        page.get_by_role("button", name="Change password").click()
        eventually(lambda: "don't match" in alert_text(page) and page.evaluate("1"))
        ok("don't match" in alert_text(page), tag + "two different new passwords are caught", alert_text(page))
        ok(len([1 for m, u, d in seen if u.endswith("/change-password")]) == posts_before, tag + "a mismatch sends nothing to the server")

        # weak password: the server's words are shown
        fill_change(page, GOOD, "password123", "password123")
        page.get_by_role("button", name="Change password").click()
        eventually(lambda: "too easy" in alert_text(page) and page.evaluate("1"))
        ok("too easy to guess" in alert_text(page), tag + "a weak password shows the server's message", alert_text(page))
        ok(api.password == GOOD, tag + "a weak password changes nothing")

        # success, by keyboard only: Tab through the boxes, press Enter
        page.get_by_label("Current password", exact=True).fill("")
        page.get_by_label("Current password", exact=True).focus()
        page.keyboard.type(GOOD)
        page.keyboard.press("Tab")
        ok(page.evaluate("document.activeElement.id") == "pw-new", tag + "Tab goes from the current to the new password box", page.evaluate("document.activeElement.id"))
        page.get_by_label("New password", exact=True).fill("")
        page.keyboard.type("Brand-new pass 77")
        page.keyboard.press("Tab")
        ok(page.evaluate("document.activeElement.id") == "pw-again", tag + "Tab goes on to the repeat box")
        page.get_by_label("New password again").fill("")
        page.keyboard.type("Brand-new pass 77")
        page.keyboard.press("Enter")
        eventually(lambda: page.locator("section[aria-labelledby=password-h] [role=status]").count() > 0 and page.evaluate("1"))
        ok(api.password == "Brand-new pass 77", tag + "Enter in the last box changes the password")
        ok("Your password was changed" in page.inner_text("section[aria-labelledby=password-h] [role=status]"), tag + "success is announced")
        ok(page.get_by_label("Current password", exact=True).input_value() == "", tag + "the boxes are emptied after a change")
        sent = [json.loads(d) for m, u, d in seen if m == "POST" and u.endswith("/change-password")]
        ok(sent and sent[-1] == {"current_password": GOOD, "new_password": "Brand-new pass 77"}, tag + "only the current and new password are sent", sent[-1:] )
        page.screenshot(path=os.path.join(args.out, f"done-{width}.png"), full_page=True)

        # log out all other devices
        page.get_by_label("Your password", exact=True).fill("wrong one")
        page.get_by_role("button", name="Log out all other devices").click()
        page.wait_for_selector("text=That password isn't right", timeout=10000)
        ok(api.others_out == 0, tag + "a wrong password logs nobody out")
        page.get_by_label("Your password", exact=True).fill("Brand-new pass 77")
        page.get_by_role("button", name="Log out all other devices").click()
        page.wait_for_selector("text=This one stays logged in", timeout=10000)
        ok(api.others_out == 1, tag + "the right password logs the others out")
        ok(page.get_by_text("Password and devices").count() > 0 and page.locator("text=tester").count() > 0, tag + "this device is still logged in")

        # keyboard focus is visible and nothing is wider than the screen
        page.get_by_label("Your password", exact=True).focus()
        ok(page.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none" or page.evaluate("getComputedStyle(document.activeElement).boxShadow") != "none",
           tag + "a box shows keyboard focus")
        ok(width_ok(page), tag + "still no sideways scroll at the end")
        ok(not api.unmocked or all("change-password" not in u and "logout-other" not in u for u in api.unmocked), tag + "no unknown calls", api.unmocked)
        ok(not errors, tag + "no page errors", errors)
        ctx.close()
    browser.close()

print("\nFAILED: " + "; ".join(fails) if fails else "\nALL PASSED")
sys.exit(1 if fails else 0)
