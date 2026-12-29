"""Trending page: a 200 answer with no lists in it (or empty ones) shows the empty message, not a blank page.  SITE=http://localhost:5199 python tests/browser/discovery_empty.py"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402
from run import SITE  # noqa: E402

CORS = {"Access-Control-Allow-Origin": SITE, "Access-Control-Allow-Credentials": "true", "Access-Control-Allow-Headers": "Content-Type", "Access-Control-Allow-Methods": "GET, POST, DELETE, OPTIONS"}
fails = []
with sync_playwright() as p:
    b = p.chromium.launch()
    for width in (360, 1280):
        for body in ({}, {"gainers": [], "losers": [], "volume": []}):
            api = FakeApi(logged_in=True)
            page = b.new_context(viewport={"width": width, "height": 800}).new_page()
            errs = []
            page.on("pageerror", lambda e: errs.append(str(e)))
            page.route(f"{API_ORIGIN}/**", api.handle)
            def answer(route):
                if route.request.method == "OPTIONS":
                    return route.fulfill(status=204, headers=CORS)
                route.fulfill(status=200, content_type="application/json", body=json.dumps(body), headers=CORS)
            page.route(f"{API_ORIGIN}/discovery*", lambda route, request: answer(route))
            page.goto(SITE + "/discovery", wait_until="networkidle")
            ok = not errs and len(page.inner_text("body").strip()) > 40
            print(("ok   " if ok else "FAIL ") + f"[{width}] {body or 'no lists'}", errs[:1] if not ok else "")
            if not ok:
                fails.append(1)
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
