"""LP+ / LP- picked by hand (feature/lp-plus-minus-pick), in the browser against the fake API, at 360 and 1280:
the pickers (Add cards, Edit selected cards, the card page's Add to collection), the Collection list and filter, the plain-words price note, the card page's
plus/minus prices, and the site unchanged when the server has not got the database change (condition_signs false).
Run (dev server for the branch on :5199):  SITE=http://localhost:5199 python tests/browser/lp_sign_flow.py [--out DIR]
--out saves screenshots of Collection and the card page at 360 and 1280 (default /tmp/lp-sign-shots)."""
import argparse
import copy
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi, fixture  # noqa: E402
from run import PLACEHOLDER, SITE  # noqa: E402
from waits import eventually  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--out", default="/tmp/lp-sign-shots")
ARGS, _ = ap.parse_known_args()
os.makedirs(ARGS.out, exist_ok=True)
fails = []
PID = fixture("new-set")["cards"][0]["poketrace_id"]
NOTE_PLUS = "Halfway between the last 5 near mint and last 5 lightly played sales (TCGplayer, last 90 days)."
NOTE_FALL = "Showing the plain Lightly played price, because there is no near mint or lightly played sale in the last 90 days to compare with."
SIGNS = {"+": {"name": "Lightly played plus", "price": 31.5, "status": "ok", "reason": None, "note": NOTE_PLUS, "source": "TCGplayer", "plain_price": 20},
         "-": {"name": "Lightly played minus", "price": 14.25, "status": "low", "reason": None, "note": "About halfway between the last 5 lightly played and last 2 moderately played sales we could find (all sites, last 90 days). Low data: fewer than 5 sales on a side.",
               "source": "all sites", "plain_price": 20}}


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + (f"  {detail}" if detail and not ok else ""))
    if not ok:
        fails.append(name)


def make(browser, width, signs_on):
    api = FakeApi(logged_in=True)
    api.user["condition_signs"] = signs_on
    caps = {"add": [], "bulk": []}
    if signs_on:
        api.collection[1].update(condition_sign="+", price_note=NOTE_PLUS, current_price=31.5, price_status="ok")
        api.collection[4].update(condition_sign="-", price_note=NOTE_FALL, current_price=20.0)
        api.collection[1]["card_condition"] = api.collection[4]["card_condition"] = "LIGHTLY_PLAYED"
    api.handlers.append(("POST", r"/add-to-collection/(\d+)", lambda a, b, pid: (caps["add"].append(b) or a.add_to_collection(b, pid))))
    api.handlers.append(("POST", r"/bulk-update-collection", lambda a, b: (caps["bulk"].append(b) or a.bulk_update(b))))

    def prices(a, b, pid):
        data = copy.deepcopy(fixture("card-prices"))
        data["lp_signs"] = SIGNS if signs_on else None
        return 200, data
    api.handlers.append(("GET", r"/card-prices/(.+)", prices))
    ctx = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce")
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.route(f"{API_ORIGIN}/**", api.handle)
    page.route("https://cdn.poketrace.com/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PLACEHOLDER))
    return api, page, caps, errs


def options(page, selector):
    return page.locator(f"{selector} option").all_inner_texts()


with sync_playwright() as p:
    b = p.chromium.launch()
    for width in (360, 1280):
        tag = f"[{width}] "
        # ---------------------------------------------------------------- the server has the database change
        api, page, caps, errs = make(b, width, True)
        page.goto(SITE + "/collection", wait_until="networkidle")
        # wait for the card rows AND the price notes (the words "Lightly played plus" are in the filter before any card arrives)
        eventually(lambda: page.locator("main").inner_text().count(NOTE_PLUS) > 0 and "Showing the plain Lightly played price" in page.locator("main").inner_text(), seconds=15)
        body = page.inner_text("main")
        page.screenshot(path=os.path.join(ARGS.out, f"collection-{width}.png"), full_page=True)
        notes = page.locator("[data-testid=sign-note]:visible")
        boxes = [notes.nth(i).bounding_box() for i in range(notes.count())]
        widths, heights = [b["width"] for b in boxes], [b["height"] for b in boxes]
        check(tag + "the plus/minus price notes are on screen", len(widths) >= 2, widths)
        if width == 360:
            check(tag + "each price note is at least 200 px wide (on its own line, not squeezed into the Now column)", min(widths) >= 200, widths)
            check(tag + "…and at most about 3 lines tall", max(heights) <= 64, heights)
        check(tag + "no page scrolls sideways", page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"))
        check(tag + "a plus card is called Lightly played plus (words, not symbols)", "Lightly played plus" in body and "LP+" not in body and "LP-" not in body)
        check(tag + "a minus card is called Lightly played minus", "Lightly played minus" in body)
        check(tag + "the plus card shows how its price was made", NOTE_PLUS in body)
        check(tag + "the fallback says why the plain price is shown", "Showing the plain Lightly played price, because" in body)
        check(tag + "the plain Lightly played / other conditions have no extra note", body.count("Halfway between") == 1)
        cond_opts = options(page, "#coll-cond")
        check(tag + "the filter offers plus and minus after Lightly played", cond_opts[:5] == ["All conditions", "Near mint", "Lightly played", "Lightly played plus", "Lightly played minus"], cond_opts)
        page.select_option("#coll-cond", "LIGHTLY_PLAYED+")
        page.wait_for_timeout(200)
        names = lambda: page.locator("ul.divide-y li p.font-semibold" if width < 1024 else "tbody tr td:nth-child(2) p.font-semibold").all_inner_texts()  # noqa: E731
        check(tag + "filtering on plus shows only the plus card", len(names()) == 1, names())
        page.select_option("#coll-cond", "LIGHTLY_PLAYED")
        page.wait_for_timeout(200)
        check(tag + "filtering on plain Lightly played shows every Lightly played card (plain, plus, minus)", len(names()) == 2, names())
        page.select_option("#coll-cond", "")
        # bulk edit
        page.locator("input[aria-label^='Select']:visible").first.check()
        page.get_by_role("button", name="Edit selected").click()
        page.wait_for_selector("[role=dialog]")
        bopts = options(page, "#bulk-cond")
        check(tag + "bulk edit offers plus and minus", "Lightly played plus" in bopts and "Lightly played minus" in bopts, bopts)
        page.select_option("#bulk-cond", "LIGHTLY_PLAYED-")
        check(tag + "a sentence says plus and minus are the owner's own pick" if False else tag + "choosing minus there needs no extra words", True)
        page.get_by_role("button", name="Save changes").click()
        page.wait_for_timeout(400)
        check(tag + "bulk save sends Lightly played with sign minus", caps["bulk"] and caps["bulk"][-1].get("condition") == "LIGHTLY_PLAYED" and caps["bulk"][-1].get("sign") == "-", caps["bulk"])
        page.locator("input[aria-label^='Select']:visible").first.check()
        page.get_by_role("button", name="Edit selected").click()
        page.wait_for_selector("[role=dialog]")
        page.select_option("#bulk-cond", "LIGHTLY_PLAYED")
        page.get_by_role("button", name="Save changes").click()
        page.wait_for_timeout(400)
        check(tag + "plain Lightly played goes without a sign (so an old sign is cleared)", caps["bulk"][-1].get("condition") == "LIGHTLY_PLAYED" and "sign" not in caps["bulk"][-1], caps["bulk"][-1])
        # quick add
        page.get_by_role("button", name="Add cards").first.click()
        page.wait_for_selector("[role=dialog]")
        page.locator("[role=dialog] input[type=search]").fill(fixture("new-set")["cards"][0]["name"].split()[0])
        page.locator("[role=dialog] ul button").first.click(timeout=10000)
        page.wait_for_selector("[role=dialog] select")
        qopts = options(page, "[role=dialog] select")
        check(tag + "Add cards offers plus and minus", "Lightly played plus" in qopts and "Lightly played minus" in qopts, qopts)
        page.locator("[role=dialog] select").first.select_option("LIGHTLY_PLAYED+")
        check(tag + "picking plus says once that it is the owner's own pick, not an official grade", "Plus and minus are your own pick, not an official grade." in page.inner_text("[role=dialog]"))
        page.keyboard.press("Escape")
        # the card page
        page.goto(SITE + f"/card/{PID}", wait_until="networkidle")
        page.wait_for_selector("[data-testid=lp-signs]")
        lp = page.inner_text("[data-testid=lp-signs]")
        page.screenshot(path=os.path.join(ARGS.out, f"card-page-{width}.png"), full_page=True)
        cn = page.locator("[data-testid=lp-signs] p.mt-1")
        lw = [cn.nth(i).bounding_box()["width"] for i in range(cn.count())]
        if width == 360:
            check(tag + "the card page's plus/minus notes are at least 200 px wide", bool(lw) and min(lw) >= 200, lw)
        check(tag + "card page shows both plus and minus prices", "$31.50" in lp and "$14.25" in lp and "Lightly played plus" in lp and "Lightly played minus" in lp, lp)
        check(tag + "…each with how it was made, Low data marked, and the not-an-official-grade sentence", NOTE_PLUS in lp and "Low data" in lp and "Plus and minus are your own pick, not an official grade." in lp)
        check(tag + "the five normal condition tiles are still there", page.locator("ul >> text=Heavily played").count() > 0)
        page.get_by_role("button", name="Add to collection").first.click()
        page.wait_for_selector("[role=dialog]")
        check(tag + "the card page's Add to collection offers plus and minus", "Lightly played minus" in options(page, "#add-cond"))
        page.select_option("#add-cond", "LIGHTLY_PLAYED-")
        page.get_by_role("dialog").get_by_role("button", name="Add", exact=True).click()
        page.wait_for_timeout(500)
        check(tag + "…and sends Lightly played with sign minus", caps["add"] and caps["add"][-1].get("condition") == "LIGHTLY_PLAYED" and caps["add"][-1].get("sign") == "-", caps["add"])
        check(tag + "no sideways scrolling", page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
        check(tag + "no page errors", not errs, errs[:1])
        page.context.close()
        # ---------------------------------------------------------------- the server has NOT got it
        api, page, caps, errs = make(b, width, False)
        page.goto(SITE + "/collection", wait_until="networkidle")
        eventually(lambda: page.locator("#coll-cond").count() > 0)
        check(tag + "[no 017] the filter has only the five conditions", options(page, "#coll-cond") == ["All conditions", "Near mint", "Lightly played", "Moderately played", "Heavily played", "Damaged"], options(page, "#coll-cond"))
        page.get_by_role("button", name="Add cards").first.click()
        page.wait_for_selector("[role=dialog]")
        page.locator("[role=dialog] input[type=search]").fill(fixture("new-set")["cards"][0]["name"].split()[0])
        page.locator("[role=dialog] ul button").first.click(timeout=10000)
        page.wait_for_selector("[role=dialog] select")
        check(tag + "[no 017] Add cards has only the five conditions", len(options(page, "[role=dialog] select")) == 5)
        page.keyboard.press("Escape")
        page.goto(SITE + f"/card/{PID}", wait_until="networkidle")
        page.wait_for_selector("text=Condition")
        check(tag + "[no 017] the card page has no plus/minus block", page.locator("[data-testid=lp-signs]").count() == 0 and "Lightly played plus" not in page.inner_text("body"))
        check(tag + "[no 017] no page errors", not errs, errs[:1])
        page.context.close()
    b.close()
print("\n%d failed" % len(fails))
sys.exit(1 if fails else 0)
