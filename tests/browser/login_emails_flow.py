"""Login by username or email, the "confirm my email" page (good, used, expired, unknown link) and the Settings email status, at 360 and 1280,
against the fake API (nothing real is contacted).
Run (dev server on :5199, from the repo root):  python tests/browser/login_emails_flow.py [--site http://localhost:5199] [--out DIR]"""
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
ap.add_argument("--out", default="/tmp/login-emails-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []


def ok(cond, msg, extra=None):
    print(("PASS " if cond else "FAIL ") + msg + ("" if cond or extra is None else f"  {extra}"))
    if not cond:
        fails.append(msg)


def new_page(browser, api, width):
    ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    errors, seen = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: seen.append((r.method, r.url, r.post_data if r.method == "POST" else None)))
    return ctx, page, errors, seen


def confirm_api(state, logged_in=False):
    """state: what the link is: ok | used | expired | unknown. The Confirm button works only for 'ok'."""
    api = FakeApi(logged_in=logged_in)
    api.confirmed = False
    api.handlers.append(("GET", r"/confirm-email/status", lambda a, b: (200, {"state": state})))

    def confirm(a, b):
        if state != "ok":
            return 400, {"error": "This link is invalid or has expired.", "state": state}
        a.confirmed = True
        return 200, {"success": True}
    api.handlers.append(("POST", r"/confirm-email", confirm))
    return api


def settings_api(confirmed, sending):
    api = FakeApi(logged_in=True)
    api.user.update(email="tester@example.com", email_confirmed=confirmed, email_sending=sending)
    api.resends = 0

    def resend(a, b):
        a.resends += 1
        if a.resends > 3:
            return 429, {"error": "You asked for the email a few times already. Please wait an hour and try again."}
        return 200, {"message": "We sent the link. It can take a minute."}
    api.handlers.append(("POST", r"/resend-confirmation", resend))
    return api


def login_ok(api, body):
    """Answers like the real /login: any username or email with a password other than 'wrong' gets in."""
    if body.get("password") == "wrong":
        return 401, {"error": "Invalid username or password"}
    api.user = {"id": 1, "username": "tester", "email": "tester@example.com"}
    return 200, {"success": True, "user": api.user}


def width_ok(page):
    return page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1")


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for width in (360, 1280):
        tag = f"[{width}] "
        # ------------------------------------------------ login by username or by email
        for who, name in (("tester", "username"), ("Tester@Example.com ", "email")):
            api = FakeApi(logged_in=False)
            api.handlers.append(("POST", r"/login", login_ok))
            ctx, page, errors, seen = new_page(browser, api, width)
            page.goto(args.site + "/login", wait_until="networkidle")
            ok(page.get_by_label("Username or email").count() == 1, tag + "the login box is labelled 'Username or email'")
            ok("Your username" not in page.content(), tag + "no old 'Your username' text is left")
            page.get_by_label("Username or email").fill(who)
            page.get_by_label("Password").fill("secret-pass-1")
            if name == "username":
                page.screenshot(path=os.path.join(args.out, f"login-{width}.png"), full_page=True)
            page.get_by_role("button", name="Log in").click()
            eventually(lambda: page.evaluate("1") and any(m == "POST" and u.endswith("/login") for m, u, d in seen))
            sent = [json.loads(d) for m, u, d in seen if m == "POST" and u.endswith("/login")]
            ok(bool(sent) and sent[0]["username"].strip() == who.strip(), tag + f"login by {name} sends what was typed", sent)
            eventually(lambda: page.evaluate("location.pathname") == "/")       # a page call, so the browser events are handled while waiting
            ok(page.url.rstrip("/") == args.site.rstrip("/"), tag + f"login by {name} leads home", page.url)
            ok(not errors, tag + f"no page errors ({name})", errors)
            ctx.close()
        api = FakeApi(logged_in=False)
        ctx, page, errors, seen = new_page(browser, api, width)
        page.goto(args.site + "/login", wait_until="networkidle")
        page.get_by_label("Username or email").fill("nobody@example.com")
        page.get_by_label("Password").fill("wrong")
        page.get_by_role("button", name="Log in").click()
        page.wait_for_selector("[role=alert]", timeout=10000)
        ok("Invalid username or password" in page.inner_text("[role=alert]"), tag + "the error text is unchanged")
        page.get_by_label("Username or email").focus()
        ok(page.evaluate("getComputedStyle(document.activeElement).outlineStyle") != "none" or page.evaluate("getComputedStyle(document.activeElement).boxShadow") != "none", tag + "the box shows keyboard focus")
        ctx.close()

        # ------------------------------------------------ the confirm page
        for state in ("ok", "used", "expired", "unknown"):
            api = confirm_api(state)
            ctx, page, errors, seen = new_page(browser, api, width)
            page.goto(args.site + "/confirm-email?token=" + "a" * 43, wait_until="networkidle")
            if state == "ok":
                page.wait_for_selector("button:has-text('Confirm my email')", timeout=10000)
                eventually(lambda: page.get_by_role("button", name="Confirm my email").is_enabled())
                ok(not api.confirmed, tag + "opening the link does not confirm (only the button does)")
                ok(not any(m == "POST" and u.endswith("/confirm-email") for m, u, d in seen), tag + "no POST was made by just opening the page")
                page.screenshot(path=os.path.join(args.out, f"confirm-{width}.png"), full_page=True)
                page.get_by_role("button", name="Confirm my email").click()
                page.wait_for_selector("text=Email confirmed", timeout=10000)
                ok(api.confirmed, tag + "the button confirms")
                post = [json.loads(d) for m, u, d in seen if m == "POST" and u.endswith("/confirm-email")]
                ok(post and post[0]["token"] == "a" * 43, tag + "the button sends the link's secret", post)
                page.screenshot(path=os.path.join(args.out, f"confirm-done-{width}.png"), full_page=True)
            else:
                want = {"used": "Already used", "expired": "This link has expired", "unknown": "This link doesn't work"}[state]
                page.wait_for_selector(f"text={want}", timeout=10000)
                ok(page.get_by_role("button", name="Confirm my email").count() == 0, tag + f"a {state} link offers no Confirm button")
                ok(not api.confirmed, tag + f"a {state} link confirms nothing")
                page.screenshot(path=os.path.join(args.out, f"confirm-{state}-{width}.png"), full_page=True)
            ok(width_ok(page), tag + f"confirm page ({state}) does not scroll sideways")
            ok(not errors, tag + f"no page errors on the confirm page ({state})", errors)
            ctx.close()
        api = confirm_api("ok")
        ctx, page, errors, seen = new_page(browser, api, width)
        page.goto(args.site + "/confirm-email", wait_until="networkidle")           # a link cut off: no secret
        page.wait_for_selector("text=This link doesn't work", timeout=10000)
        ok(not any("/confirm-email/status" in u for m, u, d in seen), tag + "a link with no secret does not even ask the server")
        ctx.close()

        # ------------------------------------------------ Settings
        api = settings_api(False, True)
        ctx, page, errors, seen = new_page(browser, api, width)
        page.goto(args.site + "/settings", wait_until="networkidle")
        page.wait_for_selector("text=Email not confirmed", timeout=10000)
        ok(page.get_by_role("button", name="Send the link").count() == 1, tag + "'Email not confirmed' offers 'Send the link'")
        page.screenshot(path=os.path.join(args.out, f"settings-not-confirmed-{width}.png"), full_page=True)
        btn = page.get_by_role("button", name="Send the link")
        btn.click()
        page.wait_for_selector("text=We sent the link", timeout=10000)
        ok(True, tag + "sending the link says so")
        for _ in range(3):
            eventually(lambda: page.get_by_role("button", name="Send the link").is_enabled())
            page.get_by_role("button", name="Send the link").click()
            eventually(lambda: api.resends >= 2)
        page.wait_for_selector("text=a few times already", timeout=10000)
        ok(page.locator("[role=alert]").first.is_visible(), tag + "the 3-an-hour limit is explained")
        page.screenshot(path=os.path.join(args.out, f"settings-limit-{width}.png"), full_page=True)
        ok(width_ok(page), tag + "Settings does not scroll sideways")
        page.get_by_role("button", name="Send the link").focus()
        ok(page.evaluate("document.activeElement.textContent").strip().startswith("Send the link"), tag + "the button can be reached with the keyboard")
        ok(not errors, tag + "no page errors on Settings", errors)
        ctx.close()

        api = settings_api(True, True)
        ctx, page, errors, seen = new_page(browser, api, width)
        page.goto(args.site + "/settings", wait_until="networkidle")
        page.wait_for_selector("text=Email confirmed", timeout=10000)
        ok(page.get_by_role("button", name="Send the link").count() == 0, tag + "a confirmed address has no 'Send again'")
        page.screenshot(path=os.path.join(args.out, f"settings-confirmed-{width}.png"), full_page=True)
        ctx.close()

        for label, confirmed, sending in (("no key", False, False), ("before the database change", None, False)):
            api = settings_api(confirmed, sending)
            ctx, page, errors, seen = new_page(browser, api, width)
            page.goto(args.site + "/settings", wait_until="networkidle")
            page.wait_for_selector("text=Your account", timeout=10000)
            eventually(lambda: page.evaluate("1") and any("/me" in u for m, u, d in seen))
            page.wait_for_timeout(300)
            body = page.inner_text("main")
            ok("Email confirmed" not in body and "Email not confirmed" not in body and "Send the link" not in body,
               tag + f"{label}: Settings shows no email status and offers no 'Send the link'", body[:200])
            ctx.close()

    browser.close()

print("\nALL PASSED" if not fails else f"\n{len(fails)} FAILED")
sys.exit(1 if fails else 0)
