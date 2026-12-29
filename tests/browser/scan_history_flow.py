"""Scan history in the browser (fake API): the scanner passes its scan id back on add/watch, and the owner-only
Recent scans page lists scans, filters misses, shows photos only when there is one, and says "not found" to others.
Run (dev server on :5199, from the repo root):  ~/pw/bin/python tests/browser/scan_history_flow.py [--site http://localhost:5199]"""
import argparse
import json
import os
import re
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default="/tmp/scanhistory-shots")
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
PNG = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")
CARDS = fixture("new-set")["cards"][:3]
ROWS = [{"poketrace_id": c["poketrace_id"], "name": c["name"], "set_name": c["set_name"], "number": "173/167",
         "image": c["image_url"], "display_price": c["price"]} for c in CARDS]
fails = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def scan(a, b):
    return 200, {"detected_name": None, "detected_number": None, "matches": ROWS, "how": "image", "unsure": False,
                 "scan_id": 77, "scan_owner": True}


def one(sid, miss, photo, picked=None):
    return {"id": sid, "at": "2026-12-04T12:30:00", "user": "owner", "how": "image", "read_text": "Mew" if sid == 1 else None, "slab": None,
            "top": [{"id": "a", "score": 81, "name": "Mew ex", "set": "30th", "number": "158"}, {"id": "b", "score": 70, "name": "Mew", "set": "Base", "number": "8"}],
            "best_match": "a" if not miss else None, "confident": not miss, "took_ms": 2900, "has_photo": photo,
            "picked_id": picked, "picked": {"name": "Mew - B/RGB", "set": "30th", "number": "B"} if picked else None,
            "picked_action": "collection" if picked else None, "miss": miss}


SCANS = [one(1, False, True), one(2, True, False, picked="zzz"), one(3, True, False)]


def history(a, b, query=""):
    if "misses=1" in query:
        return 200, {"scans": [s for s in SCANS if s["miss"]], "keep_days": 90}
    return 200, {"scans": SCANS, "keep_days": 90}


def new_page(browser, api):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, reduced_motion="reduce")
    page = ctx.new_page()
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    errors, seen = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    def note(r):
        try:
            body = r.post_data
        except Exception:                                                   # a binary photo upload
            body = None
        seen.append((r.method, r.url, body))
    page.on("request", note)
    return ctx, page, errors, seen


with sync_playwright() as pw:
    browser = pw.chromium.launch()

    # --- 1. the scan id travels back on watch and add
    api = FakeApi(logged_in=True)
    api.handlers.append(("POST", r"/scan-card", scan))
    ctx, page, errors, seen = new_page(browser, api)
    page.goto(args.site + "/scanner")
    page.locator("input[type=file]").set_input_files({"name": "x.png", "mimeType": "image/png", "buffer": PNG})
    page.wait_for_selector("text=/Matches|Which one is yours/", timeout=10000)
    ok(page.get_by_role("link", name="Recent scans").count() == 1, "owner sees a 'Recent scans' link under the results")
    page.get_by_role("button", name="Add to watchlist").first.click()
    page.wait_for_selector("text=/Added to your watchlist|Already on your watchlist/", timeout=10000)
    ok(any("/save-card-poketrace/" in u and "scan=77" in u for _, u, _ in seen), "watch passes ?scan=77")
    page.get_by_role("button", name="Add to collection").first.click()
    page.locator("form button[type=submit]").click()
    page.wait_for_selector("text=Added to your collection", timeout=10000)
    adds = [d for m, u, d in seen if m == "POST" and "/add-to-collection/" in u]
    ok(bool(adds) and json.loads(adds[-1]).get("scan_id") == 77, "add-to-collection body carries scan_id 77")
    ok(not errors, "scanner: no page errors")
    ctx.close()

    # --- 2. the owner's history page
    api = FakeApi(logged_in=True)
    api.handlers.append(("GET", r"/admin/scans$", history))
    ctx, page, errors, seen = new_page(browser, api)
    page.route(re.compile(r".*/admin/scans\?.*misses=1.*"), lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(history(None, None, "misses=1")[1]),
        headers={"Access-Control-Allow-Origin": r.request.headers.get("origin", "*"), "Access-Control-Allow-Credentials": "true"}))
    page.route(f"{API_ORIGIN}/admin/scans/*/photo", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG))
    page.goto(args.site + "/scan-history")
    page.wait_for_selector("text=Recent scans", timeout=10000)
    page.wait_for_selector("text=Mew ex", timeout=10000)
    body = page.inner_text("main")
    ok(page.locator("img[alt^='Photo of scan']").count() == 1, "only the scan with a photo shows a thumbnail")
    ok("No photo" in body, "scans without a photo say so")
    ok("Person chose something else (collection)" in body and "Mew - B/RGB" in body, "a different pick is shown")
    ok("Not sure, and nothing chosen" in body, "an unsure scan nobody picked from is shown")
    page.get_by_role("button", name="Misses").click()
    page.wait_for_function("document.querySelectorAll('main li').length === 2", timeout=10000)
    ok(True, "Misses filter shows only the 2 misses")
    page.screenshot(path=f"{args.out}/history-390.png", full_page=True)
    ok(not errors, "history: no page errors")
    ctx.close()

    # --- 2b. a saved photo that can't be read shows the plain "No photo" box, not a broken icon
    api = FakeApi(logged_in=True)
    api.handlers.append(("GET", r"/admin/scans$", history))
    ctx, page, errors, seen = new_page(browser, api)
    page.route(re.compile(r".*/admin/scans\?.*misses=1.*"), lambda r: r.fulfill(
        status=200, content_type="application/json", body=json.dumps(history(None, None, "misses=1")[1]),
        headers={"Access-Control-Allow-Origin": r.request.headers.get("origin", "*"), "Access-Control-Allow-Credentials": "true"}))
    page.route(f"{API_ORIGIN}/admin/scans/*/photo", lambda r: r.fulfill(status=404, body="gone"))
    page.goto(args.site + "/scan-history")
    page.wait_for_selector("text=Mew ex", timeout=10000)
    page.wait_for_timeout(500)
    ok(page.locator("img[alt^='Photo of scan']").count() == 0 and page.inner_text("main").count("No photo") == 3, "an unreadable photo falls back to 'No photo'")
    ctx.close()

    # --- 3. anyone else gets "not found"
    api = FakeApi(logged_in=True)
    api.handlers.append(("GET", r"/admin/scans$", lambda a, b, q="": (404, {"error": "Not found"})))
    ctx, page, errors, seen = new_page(browser, api)
    page.goto(args.site + "/scan-history")
    page.wait_for_selector("text=Page not found", timeout=10000)
    ok("Recent scans" not in page.inner_text("main"), "a non-owner sees no history, only 'Page not found'")
    ctx.close()
    browser.close()

print(f"\n{len(fails)} failed")
sys.exit(1 if fails else 0)
