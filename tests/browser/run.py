"""Browser check of the dev site (npm run dev on :5173) against the fake API.

For every page x width x (logged out / logged in): a full-page screenshot, a contrast audit of every visible
text element against the real background behind it, console/page errors, horizontal overflow, and API
routes the fake doesn't know. Exit code 1 if anything fails.

Setup once (a separate venv; nothing is added to the app's venv):
    python3 -m venv ~/pw && ~/pw/bin/pip install playwright==1.58.0 && ~/pw/bin/playwright install chromium
Run (from the repo root, with the dev server up):
    ~/pw/bin/python tests/browser/run.py --out /tmp/shots
    ~/pw/bin/python tests/browser/run.py --pages / /card/x --widths 390 --only-in
"""
import argparse
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402

SITE = os.environ.get("SITE", "http://localhost:5173")
if "--site" in sys.argv:                       # the same option the other browser tests have: --site http://localhost:5199
    SITE = sys.argv[sys.argv.index("--site") + 1]
WIDTHS = [360, 390, 768, 1280]
CARD = fixture("new-set")["cards"][0]["poketrace_id"]
PAGES_OUT = ["/", f"/card/{CARD}", "/discovery", "/login", "/signup", "/forgot-password", "/reset-password?token=abc", "/privacy", "/terms", "/goodbye", "/invite/" + "a" * 32, "/invite/" + "c" * 32, "/does-not-exist"]
PAGES_IN = ["/", f"/card/{CARD}", "/discovery", "/portfolio", "/collection", "/watchlist", "/sold", "/trades", "/shared-with-me", "/settings", "/scanner", "/alerts", "/friends", "/friends/2"]

# A tiny gray card-shaped PNG for every card image, so tests never download from PokeTrace's CDN
PLACEHOLDER = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000100000001080200000090774f"
    "de0000000c4944415408d76338383800000204010059e3c4a40000000049454e44ae426082")

# Contrast audit: every element with its own visible text, its color against the composited background
# behind it (walking up through translucent layers). Large text (>= 24px, or >= 18.66px bold) needs 3:1.
AUDIT_JS = r"""
() => {
  const parse = (c) => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null;
    const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1] }
  const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b) }
  const over = (top, under) => { const a = top[3]; return [0, 1, 2].map(i => top[i] * a + under[i] * (1 - a)).concat(1) }
  const bgOf = (el) => { const layers = []; let unknown = false
    for (let e = el; e; e = e.parentElement) { const cs = getComputedStyle(e)
      if (cs.backgroundImage && cs.backgroundImage !== 'none' && !cs.backgroundImage.startsWith('linear-gradient(rgba(0, 0, 0, 0)')) unknown = unknown || cs.backgroundImage.includes('url(')
      const c = parse(cs.backgroundColor); if (c && c[3] > 0) { layers.push(c); if (c[3] >= 1) break } }
    let bg = [255, 255, 255, 1]; const html = parse(getComputedStyle(document.body).backgroundColor); if (html && html[3] > 0) bg = html
    for (let i = layers.length - 1; i >= 0; i--) bg = over(layers[i], bg); return { bg, unknown } }
  const out = { checked: 0, failures: [], skipped: 0 }
  for (const el of document.querySelectorAll('body *')) {
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim()); if (!own) continue
    const r = el.getBoundingClientRect(); const cs = getComputedStyle(el)
    if (!r.width || !r.height || cs.visibility === 'hidden' || +cs.opacity === 0 || el.closest('[aria-hidden="true"], .sr-only')) continue
    let fg = parse(cs.color); if (!fg) continue
    const { bg, unknown } = bgOf(el); if (unknown) { out.skipped++; continue }
    let op = 1; for (let e = el; e; e = e.parentElement) op *= +getComputedStyle(e).opacity
    fg = over([fg[0], fg[1], fg[2], fg[3] * op], bg)
    const [l1, l2] = [lum(fg), lum(bg)].sort((a, b) => b - a); const ratio = (l1 + 0.05) / (l2 + 0.05)
    const size = parseFloat(cs.fontSize), bold = +cs.fontWeight >= 700; const need = (size >= 24 || (size >= 18.66 && bold)) ? 3 : 4.5
    out.checked++
    if (ratio < need - 0.01) out.failures.push({ text: el.textContent.trim().slice(0, 50), ratio: +ratio.toFixed(2), need, tag: el.tagName })
  }
  out.overflow = document.scrollingElement.scrollWidth - window.innerWidth
  return out
}
"""


def check(browser, path, width, logged_in, out_dir, results, setup=None):
    api = FakeApi(logged_in=logged_in)
    if setup:
        setup(api)
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    page.goto(SITE + path, wait_until="networkidle")
    page.wait_for_timeout(400)
    audit = page.evaluate(AUDIT_JS)
    name = f"{'in' if logged_in else 'out'}_{path.strip('/').replace('/', '_')[:40] or 'home'}_{width}.png"
    if out_dir:
        page.screenshot(path=os.path.join(out_dir, name), full_page=True)
    errors = [e for e in errors if "favicon" not in e and "fonts.g" not in e]
    problems = []
    if audit["failures"]:
        problems.append(f"contrast: {audit['failures'][:3]}")
    if audit["overflow"] > 1:
        problems.append(f"horizontal overflow {audit['overflow']}px")
    if errors:
        problems.append(f"console: {errors[:2]}")
    if api.unmocked:
        problems.append(f"unmocked: {sorted(set(api.unmocked))}")
    results.append({"page": path, "width": width, "logged_in": logged_in, "checked": audit["checked"],
                    "skipped": audit["skipped"], "problems": problems, "shot": name})
    ctx.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pages", nargs="*")
    ap.add_argument("--widths", nargs="*", type=int, default=WIDTHS)
    ap.add_argument("--only-in", action="store_true")
    ap.add_argument("--only-out", action="store_true")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    if args.out:
        os.makedirs(args.out, exist_ok=True)
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        warm = browser.new_page()                         # first visit makes Vite compile; don't audit that one
        warm.route(f"{API_ORIGIN}/**", FakeApi().handle)
        warm.goto(SITE + "/", wait_until="networkidle")
        warm.close()
        for logged_in in ([True] if args.only_in else [False] if args.only_out else [False, True]):
            for path in args.pages or (PAGES_IN if logged_in else PAGES_OUT):
                for w in args.widths:
                    check(browser, path, w, logged_in, args.out, results)
        browser.close()
    bad = [r for r in results if r["problems"]]
    checked = sum(r["checked"] for r in results)
    for r in results:
        flag = "FAIL" if r["problems"] else "ok  "
        print(f"{flag} {'in ' if r['logged_in'] else 'out'} {r['width']:>4} {r['page'][:45]:<45} "
              f"{r['checked']:>4} texts" + (f"  {' | '.join(r['problems'])}" if r["problems"] else ""))
    print(f"\n{len(results)} page views, {checked} text elements measured, {len(bad)} with problems")
    if args.out:
        with open(os.path.join(args.out, "results.json"), "w") as f:
            json.dump(results, f, indent=1)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
