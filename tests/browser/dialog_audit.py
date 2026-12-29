"""Bug hunt list 5 (keyboard): on each logged-in page click every visible button (not the top bar) and, when a dialog opens, check:
focus goes inside it, Tab stays inside it, Escape closes it, focus comes back to the button that opened it, the dialog has a name.
Reading only: reports, never fails.   SITE=http://localhost:5199 python tests/browser/dialog_audit.py [--width 360]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PAGES_IN, PLACEHOLDER, SITE  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--width", type=int, default=1280)
args = ap.parse_args()
IN = """() => { const d = document.querySelector('[role=dialog]'); const a = document.activeElement; return {open: !!d, inside: !!(d && a && d.contains(a)),
  name: d ? (d.getAttribute('aria-label') || (document.getElementById(d.getAttribute('aria-labelledby') || '') || {}).textContent || '') : '',
  active: a ? (a.getAttribute('aria-label') || a.innerText || a.tagName).trim().slice(0, 30) : ''}; }"""
found, notes = 0, []
with sync_playwright() as p:
    b = p.chromium.launch()
    for path in PAGES_IN:
        api = FakeApi(logged_in=True)
        ctx = b.new_context(viewport={"width": args.width, "height": 900}, reduced_motion="reduce")
        page = ctx.new_page()
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
        page.goto(SITE + path, wait_until="networkidle")
        n = page.locator("main button:visible, #root button:visible").count()
        for i in range(min(n, 60)):
            btns = page.locator("main button:visible, #root button:visible")
            if i >= btns.count():
                break
            btn = btns.nth(i)
            try:
                label = (btn.get_attribute("aria-label") or btn.inner_text(timeout=500) or "?").strip()[:30]
                if btn.evaluate("e => !!e.closest('header, nav')") or btn.is_disabled():
                    continue
                btn.focus()
                btn.press("Enter")
                page.wait_for_timeout(250)
            except Exception:
                continue
            s = page.evaluate(IN)
            if s["open"]:
                found += 1
                tag = f"{path} [{label}]"
                if not s["inside"]:
                    notes.append(f"focus did not go into the dialog: {tag} (on {s['active']!r})")
                if not s["name"].strip():
                    notes.append(f"dialog has no name: {tag}")
                for _ in range(14):
                    page.keyboard.press("Tab")
                if not page.evaluate(IN)["inside"]:
                    notes.append(f"Tab leaves the dialog (no focus trap): {tag}")
                page.keyboard.press("Escape")
                page.wait_for_timeout(250)
                after = page.evaluate(IN)
                if after["open"]:
                    notes.append(f"Escape does not close: {tag}")
                    page.goto(SITE + path, wait_until="networkidle")
                else:
                    back = page.evaluate("() => { const a = document.activeElement; return a ? (a.getAttribute('aria-label') || a.innerText || a.tagName).trim().slice(0, 30) : '' }")
                    if back != label:
                        notes.append(f"focus did not come back to the opener: {tag} (went to {back!r})")
            elif page.url != SITE + path and not page.url.startswith(SITE + path):
                page.goto(SITE + path, wait_until="networkidle")
        ctx.close()
    b.close()
print(f"{found} dialogs opened at {args.width}px")
print("\n".join(sorted(set(notes))) or "no problems")
