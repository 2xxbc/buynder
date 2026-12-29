"""Bug hunt finding 5: chart date labels are the UTC day of the nightly price (03:00 UTC), also for a visitor in New York (where that is 10 PM the evening before).
The chart is a canvas, so the test records the texts it draws.  Run (dev server up):  SITE=http://localhost:5199 python tests/browser/chart_days.py"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import PLACEHOLDER, SITE, CARD  # noqa: E402

fails = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


HISTORY = [{"price": 10 + i, "recorded_at": f"Sun, {20 + i} Dec 2026 03:00:00 GMT"} for i in range(0, 8)]
SPY = "window.__texts = []; const f = CanvasRenderingContext2D.prototype.fillText; CanvasRenderingContext2D.prototype.fillText = function (t, ...a) { window.__texts.push(String(t)); return f.call(this, t, ...a) }"

with sync_playwright() as p:
    b = p.chromium.launch()
    for tz, width in (("America/New_York", 390), ("America/Los_Angeles", 1280), ("Europe/Berlin", 1280), ("Pacific/Auckland", 390)):
        api = FakeApi(logged_in=True)
        api.handlers.append(("GET", r"/price-history/(\d+)", lambda _a, _b, _i: (200, {"history": HISTORY})))
        ctx = b.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce", timezone_id=tz, locale="en-US")
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(SPY)
        page.route(f"{API_ORIGIN}/**", api.handle)
        page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
        page.goto(f"{SITE}/card/{CARD}", wait_until="networkidle")
        page.wait_for_timeout(1200)
        texts = page.evaluate("window.__texts")
        days = sorted({t for t in texts if t.startswith("12/")})
        check(f"{tz}: the first nightly point (Dec 20, 03:00 UTC) is labelled 12/20/2026", "12/20/2026" in days, days)
        check(f"{tz}: and no label is a day early (12/19/2026)", "12/19/2026" not in days, days)
        check(f"{tz}: no page errors", not errors, errors[:2])
        ctx.close()
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
