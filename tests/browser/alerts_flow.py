"""Alerts page list states (fake API): a loading message while the list loads (no false "No alerts yet"),
the empty message, a clear error when the list can't load, and the count when there are alerts.
Run (dev server on :5199, from the repo root):  ~/pw/bin/python tests/browser/alerts_flow.py [--site http://localhost:5199]"""
import argparse
import os
import sys
import json

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/alerts-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
CARD = fixture("new-set")["cards"][0]
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def slow_empty(api, body):          # replaced below by a route the test answers by hand
    return 200, {"alerts": [], "ready": True, "max": 50}


def broken(api, body):
    return 500, {"error": "Something went wrong"}


def one_alert(api, body):
    return 200, {"alerts": [{"id": 1, "poketrace_id": CARD["poketrace_id"], "name": CARD["name"], "set_name": CARD["set_name"], "image_url": CARD["image_url"],
                             "kind": "below", "threshold": 5.0, "price": 6.0, "cond": "NM"}], "ready": True, "max": 50}


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    for label, handler, size in (("slow then empty", slow_empty, 390), ("server error", broken, 390), ("one alert", one_alert, 1280)):
        api = FakeApi(logged_in=True)
        api.handlers.append(("GET", r"/alerts", handler))
        ctx = browser.new_context(viewport={"width": size, "height": 800}, reduced_motion="reduce")
        page = ctx.new_page()
        page.route(f"{API_ORIGIN}/**", api.handle)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        held = []
        if handler is slow_empty:                              # hold the /alerts answer until the test lets it go
            page.route(f"{API_ORIGIN}/alerts", lambda r: held.append(r) if r.request.method == "GET" else r.fallback())
        page.goto(args.site + "/alerts")
        if handler is slow_empty:
            page.wait_for_selector("text=Loading your alerts", timeout=5000)
            ok("No alerts yet" not in page.inner_text("main"), f"{label}: no false 'No alerts yet' while loading")
            held[0].fulfill(status=200, content_type="application/json", body=json.dumps({"alerts": [], "ready": True, "max": 50}),
                            headers={"Access-Control-Allow-Origin": held[0].request.headers.get("origin", args.site), "Access-Control-Allow-Credentials": "true"})
            page.wait_for_selector("text=No alerts yet", timeout=8000)
            ok("Loading your alerts" not in page.inner_text("main"), f"{label}: loading message gone, empty message shown")
        elif handler is broken:
            page.wait_for_selector("text=Could not load your alerts", timeout=8000)
            ok("No alerts yet" not in page.inner_text("main"), f"{label}: an error is not shown as 'No alerts yet'")
        else:
            page.wait_for_selector("text=/1 of 50/", timeout=8000)
            ok("No alerts yet" not in page.inner_text("main"), f"{label}: count shown, no empty message")
            ok(page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), f"{label}: no sideways scroll")
        page.screenshot(path=f"{args.out}/alerts-{label.replace(' ', '-')}-{size}.png")
        ok(not errors, f"{label}: no page errors")
        ok(not api.unmocked, f"{label}: no unmocked API routes {api.unmocked}")
        ctx.close()
    browser.close()

print(f"\n{len(fails)} failed")
sys.exit(1 if fails else 0)
