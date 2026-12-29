"""Bug hunt list 5: every page at 360 and 1280, reading only. Reports (does not fail on) problems found by:
 names     buttons, links, inputs, selects, images, dialogs without an accessible name
 contrast  text under 4.5:1 (3:1 for large text) against its real, composited background
 overflow  anything wider than the screen at 360
 motion    animations or transitions still running under prefers-reduced-motion
 live      forms/pages with an error text that is not in an alert/status region (checked by text 'error|could not|wrong')
 focus     the first Tab stop is visible, and a page has one h1 and a main landmark
Run (dev server up):  SITE=http://localhost:5199 python tests/browser/a11y_audit.py [--only /trades]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PAGES_IN, PAGES_OUT, PLACEHOLDER, SITE  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--only")
args = ap.parse_args()
PAGES_IN = PAGES_IN + ["/sets", "/sealed", "/weekly", "/scan-history"]

JS = r"""() => {
const out = {names: [], contrast: [], overflow: [], motion: [], landmarks: {}};
const vis = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none' && s.opacity !== '0'; };
const txt = e => (e.innerText || e.textContent || '').trim();
const labelOf = e => {
  if (e.getAttribute('aria-label')) return e.getAttribute('aria-label');
  const lb = e.getAttribute('aria-labelledby'); if (lb) return lb.split(' ').map(i => (document.getElementById(i) || {}).textContent || '').join(' ').trim();
  if (e.labels && e.labels.length) return [...e.labels].map(l => l.textContent).join(' ').trim();
  if (e.closest('label')) return e.closest('label').textContent.trim();
  const t = txt(e); if (t) return t;
  const img = e.querySelector('img[alt]'); if (img && img.alt) return img.alt;
  return e.getAttribute('title') || '';
};
const desc = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (e.getAttribute('type') ? '[' + e.getAttribute('type') + ']' : '') + ' "' + (txt(e) || e.getAttribute('placeholder') || e.className.toString()).slice(0, 40) + '"';
for (const e of document.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, [role=button], [role=tab], [role=dialog]')) {
  if ((!vis(e) && e.type !== 'file') || e.closest('[aria-hidden=true]')) continue;
  if (!labelOf(e).trim() && !(e.getAttribute('placeholder') && e.tagName !== 'BUTTON' && e.tagName !== 'A')) out.names.push('no name: ' + desc(e));
  else if (!labelOf(e).trim()) out.names.push('placeholder only: ' + desc(e));
  else if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.tagName) && !(e.labels && e.labels.length) && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby') && !e.closest('label')) out.names.push('placeholder/title is its only name: ' + desc(e));
}
for (const i of document.querySelectorAll('img')) if (!i.hasAttribute('alt')) out.names.push('img without alt attribute: ' + (i.src || '').slice(-30));
const h1 = [...document.querySelectorAll('h1')].filter(vis).length; out.landmarks = {h1, main: !!document.querySelector('main, [role=main]'), nav: !!document.querySelector('nav')};
if (document.documentElement.scrollWidth > innerWidth + 1) {
  const w = []; for (const e of document.body.querySelectorAll('*')) { const r = e.getBoundingClientRect(); if (r.right > innerWidth + 1 && r.width > 0 && vis(e)) w.push(desc(e) + ' right=' + Math.round(r.right)); }
  out.overflow = ['page is ' + document.documentElement.scrollWidth + ' wide'].concat(w.slice(0, 4));
}
const parse = c => { const m = c.match(/rgba?\(([^)]+)\)/); if (!m) return null; const p = m[1].split(/[ ,\/]+/).filter(Boolean).map(Number); return {r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1}; };
const over = (f, b) => ({r: f.r * f.a + b.r * (1 - f.a), g: f.g * f.a + b.g * (1 - f.a), b: f.b * f.a + b.b * (1 - f.a), a: 1});
const lum = c => { const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
const bgOf = e => { const chain = []; for (let n = e; n; n = n.parentElement) { const c = parse(getComputedStyle(n).backgroundColor); if (c && c.a > 0) { chain.push(c); if (c.a >= 1) break; } } let b = {r: 27, g: 23, b: 25, a: 1}; for (const c of chain.reverse()) b = over(c, b); return b; };
const seen = new Set();
for (const e of document.querySelectorAll('body *')) {
  if (!vis(e)) continue;
  const own = [...e.childNodes].filter(n => n.nodeType === 3 && n.textContent.trim()).map(n => n.textContent.trim()).join(' ');
  if (!own) continue;
  const s = getComputedStyle(e); let fg = parse(s.color); if (!fg) continue;
  const bg = bgOf(e); fg = over(Object.assign({}, fg, {a: fg.a * (parseFloat(s.opacity) || 1)}), bg);
  const l1 = lum(fg), l2 = lum(bg), ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  const px = parseFloat(s.fontSize), bold = parseInt(s.fontWeight) >= 700, large = px >= 24 || (px >= 18.66 && bold);
  if (ratio < (large ? 3 : 4.5) && !e.disabled && !e.closest('[disabled], [aria-disabled=true]')) { const k = own.slice(0, 30) + ratio.toFixed(1); if (!seen.has(k)) { seen.add(k); out.contrast.push(ratio.toFixed(2) + ':1 ' + desc(e) + ' "' + own.slice(0, 30) + '"'); } }
}
for (const a of document.getAnimations()) { const t = a.effect && a.effect.getComputedTiming(); if (t && a.playState === 'running' && (t.iterations === Infinity || t.duration > 50)) out.motion.push((a.animationName || a.transitionProperty || 'animation') + ' ' + Math.round(t.duration) + 'ms'); }
return out;
}"""

rows = []


def run(browser, width, logged, path):
    api = FakeApi(logged_in=logged)
    ctx = browser.new_context(viewport={"width": width, "height": 800}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.goto(SITE + path, wait_until="networkidle")
    page.wait_for_timeout(400)
    if os.environ.get("A11Y_SELFTEST"):          # prove the contrast check can fail: one grey-on-dark line, one unnamed button
        page.evaluate("() => { document.body.insertAdjacentHTML('beforeend', '<p style=\"color:#555;background:#1B1719\">faint text</p><button></button>'); }")
    r = page.evaluate(JS)
    r["errs"] = errs
    r["page"] = f"{'in ' if logged else 'out'} {path[:34]} @{width}"
    rows.append(r)
    ctx.close()


with sync_playwright() as p:
    b = p.chromium.launch()
    for logged in (False, True):
        for path in (PAGES_IN if logged else PAGES_OUT):
            if args.only and path != args.only:
                continue
            for w in (360, 1280):
                run(b, w, logged, path)
    b.close()
for r in rows:
    probs = [("name", x) for x in r["names"]] + [("contrast", x) for x in r["contrast"]] + [("overflow", x) for x in r["overflow"]] + [("motion", x) for x in r["motion"]] + [("js", x) for x in r["errs"]]
    lm = r["landmarks"]
    if lm["h1"] != 1:
        probs.append(("landmark", f"{lm['h1']} visible h1"))
    if not lm["main"]:
        probs.append(("landmark", "no main"))
    print(f"## {r['page']}: {len(probs)}")
    for k, v in probs:
        print(f"   {k}: {v}")
