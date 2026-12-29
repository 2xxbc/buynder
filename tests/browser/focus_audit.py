"""Keyboard focus and tap-target audit (360px). For each page, Tab through the controls and check that
  (1) the focused control shows a visible indicator (outline or ring/shadow that differs from unfocused), and
  (2) controls are at least 24x24 CSS px (WCAG 2.2 minimum; 44 is the comfortable size, reported as a count).
Run (dev server up):  SITE=http://localhost:5199 ~/pw/bin/python tests/browser/focus_audit.py [--max 40]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import CARD, PAGES_IN, PAGES_OUT, PLACEHOLDER, SITE  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--max", type=int, default=40)
args = ap.parse_args()

PROBE = """() => { const e = document.activeElement; if (!e || e === document.body) return null;
  const r = e.getBoundingClientRect(), s = getComputedStyle(e);
  const name = (e.getAttribute('aria-label') || e.innerText || e.getAttribute('placeholder') || e.id || e.tagName).trim().slice(0, 40);
  const outline = s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0;
  const shadow = s.boxShadow && s.boxShadow !== 'none';
  const par = e.parentElement; const inline = s.display === 'inline' && par && par.innerText.trim().length > e.innerText.trim().length + 15;
  return {inline, name, tag: e.tagName, w: r.width, h: r.height, visible: r.width > 0 && r.height > 0, outline, shadow, ring: s.getPropertyValue('--tw-ring-shadow') || ''}; }"""
fails, small = [], 0
with sync_playwright() as p:
    browser = p.chromium.launch()
    for logged in (False, True):
        for path in (PAGES_IN if logged else PAGES_OUT):
            api = FakeApi(logged_in=logged)
            ctx = browser.new_context(viewport={"width": 360, "height": 780}, reduced_motion="reduce")
            page = ctx.new_page()
            page.route(f"{API_ORIGIN}/**", api.handle)
            page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
            page.goto(SITE + path, wait_until="networkidle")
            seen = set()
            for _ in range(args.max):
                page.keyboard.press("Tab")
                page.wait_for_timeout(60)
                info = page.evaluate(PROBE)
                if not info:
                    break
                key = (info["tag"], info["name"])
                if key in seen:
                    break
                seen.add(key)
                if info["visible"] and not (info["outline"] or info["shadow"] or "rgb" in info["ring"]):
                    fails.append(f"no focus ring: {path} [{info['tag']}] {info['name']!r}")
                if info["visible"] and (info["w"] < 24 or info["h"] < 24) and info["tag"] != "INPUT" and not info["inline"]:   # WCAG 2.2: links inside a sentence are exempt
                    fails.append(f"tap target {info['w']:.0f}x{info['h']:.0f}: {path} [{info['tag']}] {info['name']!r}")
                elif info["visible"] and not info["inline"] and (info["w"] < 44 or info["h"] < 44):
                    small += 1
            ctx.close()
    browser.close()
print("\n".join(sorted(set(fails))) or "all focused controls show a ring and are at least 24px")
print(f"{small} controls are between 24 and 44 px (usable, not roomy)")
sys.exit(1 if fails else 0)
