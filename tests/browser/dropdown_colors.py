"""Open-list colours of every <select> on the site. Chromium paints the open list from the option's own computed
colours, so for each select we read the computed color + background of every option/optgroup and check they are
solid (not see-through) and reach 4.5:1. The system-drawn list itself is not in screenshots, so this is the check.
Dev server on :5199.  Run:  python tests/browser/dropdown_colors.py [--site http://localhost:5199]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
args = ap.parse_args()
CARD = fixture("new-set")["cards"][0]["poketrace_id"]
PAGES = ["/discovery", f"/card/{CARD}", "/collection", "/trades", "/alerts", "/friends", "/scanner", "/sets/base-set"]
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
fails = []

JS = r"""
() => {
  const parse = c => { const p = c.match(/[\d.]+/g).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1] }
  const lum = ([r, g, b]) => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) }
  const out = []
  document.querySelectorAll('select').forEach(s => {
    s.querySelectorAll('option, optgroup').forEach(o => {
      const cs = getComputedStyle(o), fg = parse(cs.color), bg = parse(cs.backgroundColor)
      const a = lum(fg), b = lum(bg), ratio = (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05)
      out.push({ select: s.id || s.className.slice(0, 30), text: o.textContent.slice(0, 24), disabled: o.disabled, alpha: bg[3], ratio: Math.round(ratio * 100) / 100 })
    })
  })
  return out
}
"""

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    total = 0
    for width in (360, 1280):
        for path in PAGES:
            ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
            page = ctx.new_page()
            page.route(f"{API_ORIGIN}/**", FakeApi(logged_in=True).handle)
            page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
            page.goto(args.site + path)
            page.wait_for_timeout(1500)
            rows = page.evaluate(JS)
            total += len(rows)
            bad = [r for r in rows if r["alpha"] < 1 or r["ratio"] < 4.5]
            print(f"{'FAIL' if bad else 'PASS'} {width}px {path}: {len(rows)} option rows, {len(bad)} bad")
            for r in bad[:5]:
                print("   ", r)
            fails += bad
            ctx.close()
    # a select of every kind (light pill, translucent field, disabled row, optgroup) on a page that has the rule
    ctx = browser.new_context(viewport={"width": 360, "height": 800})
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", FakeApi(logged_in=True).handle)
    page.goto(args.site + "/discovery")
    page.wait_for_timeout(800)
    page.evaluate("""() => { const d = document.createElement('div'); d.innerHTML =
      '<select class="bg-chalk text-stage"><option>Light pill</option><option disabled>Disabled row</option></select>' +
      '<select class="bg-chalk/[0.06] text-chalk"><optgroup label="Group"><option>In group</option></optgroup></select>';
      document.body.appendChild(d) }""")
    rows = page.evaluate(JS)
    mine = [r for r in rows if r["text"] in ("Light pill", "Disabled row", "In group", "Group")]
    print(f"synthetic rows seen: {[r['text'] for r in mine]}")
    for r in mine:
        good = r["alpha"] == 1 and r["ratio"] >= 4.5
        print(("PASS " if good else "FAIL ") + f"synthetic {r['text']}: ratio {r['ratio']}, alpha {r['alpha']}")
        if not good:
            fails.append(r)
    browser.close()
print(f"{total} option rows checked on real pages; {len(fails)} failed")
sys.exit(1 if fails else 0)
