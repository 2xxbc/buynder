"""Friend trades with TWO signed-in people (two browser contexts, one shared in-memory fake server for offers): Ann builds an offer ("With a friend"),
nothing moves, Bo sees the count on the Trades tab and the offer, answers it (accept, with a copy to pick for a private card, then decline), Ann sees the
answer and can cancel her own open offer. Also: no friends, and a server without the feature (hidden choice). 390 and 1280 px, screenshots.
Run (dev server for the branch on :5199):  python tests/browser/friend_trades.py [--site http://localhost:5199]"""
import argparse
import os
import sys

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fake_api import API_ORIGIN, FakeApi  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--site", default="http://localhost:5199")
ap.add_argument("--out", default=os.path.expanduser("~/buynder-screens/friend-trades"))
args = ap.parse_args()
os.makedirs(args.out, exist_ok=True)
fails = []
PIC = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


class Server:
    """What the real API keeps for the two people: offers (nothing else moves in this fake)."""
    def __init__(self):
        self.offers, self.next = [], 1
        self.sent = []

    def item(self, i, d):
        return {"id": 100 * d["id"] + i, "name": d["name"], "set_name": "S", "image_url": PIC, "poketrace_id": d.get("poketrace_id"), "card_condition": d.get("card_condition"),
                "quantity": d.get("quantity", 1), "agreed_value": d.get("agreed_value"), "exact_copy": bool(d.get("collection_id"))}

    def view(self, me):
        out = []
        for o in self.offers:
            if me not in (o["from"], o["to"]):
                continue
            mine = o["from"] == me
            give = [dict(i) for i in (o["give"] if mine else o["want"])]
            get = [dict(i) for i in (o["want"] if mine else o["give"])]
            if not mine and o["status"] == "open":
                for g in give:
                    if not g["exact_copy"]:
                        g["my_copies"] = [{"collection_id": 71, "card_condition": "NEAR_MINT", "quantity": 1, "date_added": "Sun, 27 Dec 2026 00:00:00 GMT"},
                                          {"collection_id": 72, "card_condition": "HEAVILY_PLAYED", "quantity": 1, "date_added": "Fri, 05 Jun 2026 13:45:10 GMT"}]
            d = o["cash_direction"] if mine else {"paid": "received", "received": "paid"}.get(o["cash_direction"], o["cash_direction"])
            out.append({"id": o["id"], "direction": "outgoing" if mine else "incoming", "status": o["status"], "other": {"id": o["to"] if mine else o["from"], "username": "bo" if mine else "ann"},
                        "created_at": "2026-12-28T10:00:00", "resolved_at": None, "cash_amount": o["cash"], "cash_direction": d, "notes": o["notes"], "i_give": give, "i_get": get})
        return out


def person(pw, server, uid, name, width, friends_list, available=True):
    browser = pw.chromium.launch()
    page = browser.new_context(viewport={"width": width, "height": 900}, reduced_motion="reduce").new_page()
    api = FakeApi(logged_in=True)
    api.user.update({"id": uid, "username": name})
    H = api.handlers
    H.append(("GET", r"/friends", lambda _a, _b: (200, {"friends": friends_list, "available": True, "mine": {}})))
    H.append(("GET", r"/friends/2/collection", lambda _a, _b: (200, {"username": "bo", "items": [
        {"collection_id": 51, "name": "Bo Card", "set_name": "S", "image_url": "", "poketrace_id": "pt-bo", "quantity": 1, "card_condition": "LIGHTLY_PLAYED", "current_price": 5, "total_value": 5}]})))
    H.append(("GET", r"/trades", lambda _a, _b: (200, {"trades": []})))
    H.append(("GET", r"/poketrace-search/.*", lambda _a, _b: (200, {"results": [{"poketrace_id": "pt-x", "name": "Typed Card", "set_name": "S", "image": "", "display_price": "3.00"}]})))
    if available:
        H.append(("GET", r"/trade-offers", lambda _a, _b: (200, {"available": True, "offers": server.view(uid)})))
        H.append(("GET", r"/trade-offers/count", lambda _a, _b: (200, {"available": True, "incoming_open": sum(1 for o in server.view(uid) if o["direction"] == "incoming" and o["status"] == "open")})))
        H.append(("POST", r"/trade-offers", lambda _a, body: server_send(server, uid, body)))
        for verb in ("accept", "decline", "cancel"):
            H.append(("POST", rf"/trade-offers/(\d+)/{verb}", lambda _a, body, oid, v=verb: server_answer(server, uid, int(oid), v, body)))
    else:
        H.append(("GET", r"/trade-offers", lambda _a, _b: (200, {"available": False, "offers": [], "incoming_open": 0})))
        H.append(("GET", r"/trade-offers/count", lambda _a, _b: (200, {"available": False, "incoming_open": 0})))
    page.route(f"{API_ORIGIN}/**", api.handle)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return browser, page, errors


def server_send(server, uid, body):
    server.sent.append(body)
    o = {"id": server.next, "from": uid, "to": body["to_user"], "status": "open", "cash": body["cash_amount"], "cash_direction": body["cash_direction"], "notes": body["notes"] or None, "give": [], "want": []}
    for key, lst in (("give", body["give"]), ("want", body["want"])):
        o[key] = [server.item(i, {**d, "id": server.next, "card_condition": "NEAR_MINT" if d.get("collection_id") else None}) for i, d in enumerate(lst)]
    server.next += 1
    server.offers.append(o)
    return 200, {"success": True, "offer_id": o["id"]}


def server_answer(server, uid, oid, verb, body):
    o = next((x for x in server.offers if x["id"] == oid), None)
    right = o and ((verb == "cancel" and o["from"] == uid) or (verb != "cancel" and o["to"] == uid))
    if not right:
        return 404, {"error": "Offer not found."}
    if o["status"] != "open":
        return 409, {"error": f"This offer is not open any more (it was {o['status']}). Nothing moved."}
    if verb == "accept":
        needs = [i for i in o["want"] if not i["exact_copy"]]
        if needs and not (body.get("picks") or {}).get(str(needs[0]["id"])):
            return 409, {"error": "Pick which copy you give. Nothing moved."}
    o["status"] = {"accept": "accepted", "decline": "declined", "cancel": "cancelled"}[verb]
    return 200, {"success": True}


FRIENDS_ANN = [{"id": 2, "username": "bo", "shares_collection": True, "shares_watchlist": False}]
FRIENDS_ANN_PRIVATE = [{"id": 2, "username": "bo", "shares_collection": False, "shares_watchlist": False}]


def run(width):
    n = str(width)
    pw = sync_playwright().start()
    server = Server()
    ann_b, ann, ann_err = person(pw, server, 1, "ann", width, FRIENDS_ANN)
    bo_b, bo, bo_err = person(pw, server, 2, "bo", width, [{"id": 1, "username": "ann", "shares_collection": False, "shares_watchlist": False}])
    ann.goto(args.site + "/trades")
    ann.wait_for_selector("text=Log a trade")
    ann.get_by_role("button", name="Log a trade").click()
    ann.get_by_role("button", name="With a friend").click()
    ann.get_by_label("Friend", exact=True).select_option("2")
    ann.wait_for_selector("text=Bo Card")
    ann.get_by_role("button", name="Bo Card").click()
    ann.get_by_placeholder("Filter your cards…").fill("")
    first = ann.locator("ul.max-h-56").first.locator("button").first
    first.click()
    ann.get_by_label("Cash involved?").select_option("paid")
    ann.get_by_label("Cash amount").fill("2")
    ann.get_by_label("Note (optional)").fill("League night")
    ok(ann.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{n}] offer form: no sideways scrolling")
    box = ann.get_by_text("Cards your friend gives", exact=True).locator("xpath=..").inner_text()
    ok("price paid" not in box.lower() and "Bo Card" in box, f"[{n}] the friend's card is never shown with a price paid")
    ann.screenshot(path=f"{args.out}/offer-form-{n}.png", full_page=True)
    ann.get_by_role("button", name="Send offer").click()
    ann.wait_for_selector("text=Waiting for an answer")
    sent = server.sent[0]
    ok(sent["to_user"] == 2 and len(sent["give"]) == 1 and len(sent["want"]) == 1 and sent["want"][0]["collection_id"] == 51 and sent["cash_direction"] == "paid", f"[{n}] the offer is sent with exact copies and cash")
    ok("price_paid" not in str(sent), f"[{n}] no price paid in the offer")
    ok(ann.get_by_test_id("cancel").count() == 1 and ann.get_by_test_id("accept").count() == 0, f"[{n}] the sender can cancel, not accept")
    ann.screenshot(path=f"{args.out}/sent-{n}.png", full_page=True)

    bo.goto(args.site + "/trades")
    bo.wait_for_selector("text=ann sent you an offer")
    ok(bo.get_by_test_id("offers-badge").inner_text().startswith("1"), f"[{n}] Bo's Trades tab shows a count of 1")
    pics = bo.locator("[data-testid^=offer-] img").count()
    ok(pics == 2, f"[{n}] each card in the offer has its small picture ({pics} pictures for 2 cards)")
    ok(ann.locator("[data-testid^=offer-] img").count() == 2, f"[{n}] ... also on the sender's side")
    ok(bo.get_by_test_id("accept").count() == 1 and bo.get_by_test_id("cancel").count() == 0, f"[{n}] the friend can accept or decline, not cancel")
    ok("Nothing moves until you accept" in bo.inner_text("body"), f"[{n}] says nothing moves until accepted")
    ok("Cash: you get $2.00" in bo.inner_text("body"), f"[{n}] cash is flipped for the friend")
    ok(bo.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), f"[{n}] Bo's page: no sideways scrolling")
    bo.screenshot(path=f"{args.out}/received-{n}.png", full_page=True)
    bo.get_by_test_id("accept").click()
    bo.wait_for_selector("text=Answered offers")
    ok(server.offers[0]["status"] == "accepted", f"[{n}] accepting works")
    ok(bo.get_by_test_id("offers-badge").count() == 0, f"[{n}] the count goes away")
    ann.reload()
    ann.wait_for_selector("text=Answered offers")
    ann.get_by_text("Answered offers").click()
    ok("Accepted" in ann.inner_text("body"), f"[{n}] Ann sees it was accepted")
    ok(ann.get_by_test_id("cancel").count() == 0, f"[{n}] an answered offer has no buttons")
    ok(not ann_err and not bo_err, f"[{n}] no page errors {ann_err + bo_err}")
    ann_b.close(); bo_b.close()

    # a private friend: Ann types the card; Bo has two copies and must pick one; then declines a second offer
    server = Server()
    ann_b, ann, ann_err = person(pw, server, 1, "ann", width, FRIENDS_ANN_PRIVATE)
    bo_b, bo, bo_err = person(pw, server, 2, "bo", width, [{"id": 1, "username": "ann", "shares_collection": False, "shares_watchlist": False}])
    ann.goto(args.site + "/trades")
    ann.get_by_role("button", name="Log a trade").click()
    ann.get_by_role("button", name="With a friend").click()
    ann.get_by_label("Friend", exact=True).select_option("2")
    ok(ann.get_by_test_id("private-note").count() == 1, f"[{n}] a private collection says so and offers search")
    ann.get_by_placeholder("Search a card to add…").fill("typed")
    ann.locator("ul.absolute button", has_text="Typed Card").first.click(timeout=10000)
    ann.screenshot(path=f"{args.out}/offer-private-{n}.png", full_page=True)
    ann.get_by_role("button", name="Send offer").click()
    ann.wait_for_selector("text=Waiting for an answer")
    ok(server.sent[0]["want"][0].get("collection_id") is None and server.sent[0]["want"][0]["poketrace_id"] == "pt-x", f"[{n}] a private card is sent by card, not by copy")
    bo.goto(args.site + "/trades")
    bo.wait_for_selector("text=Which copy of Typed Card do you give?")
    ok(bo.get_by_test_id("accept").is_disabled(), f"[{n}] Accept waits until a copy is picked")
    bo.get_by_label("Which copy of Typed Card do you give?").select_option("72")
    ok(bo.get_by_test_id("accept").is_enabled(), f"[{n}] ... and works after")
    ok("added Dec 27, 2026" in bo.inner_text("body") or "Heavily played" in bo.inner_text("body"), f"[{n}] copies are described")
    bo.screenshot(path=f"{args.out}/pick-copy-{n}.png", full_page=True)
    bo.get_by_test_id("decline").click()
    bo.wait_for_selector("text=Answered offers")
    ok(server.offers[0]["status"] == "declined", f"[{n}] declining works")
    # Ann sends another and cancels it
    ann.get_by_role("button", name="Log a trade").click()
    ann.get_by_role("button", name="With a friend").click()
    ann.get_by_label("Friend", exact=True).select_option("2")
    ann.get_by_placeholder("Search a card to add…").fill("typed")
    ann.locator("ul.absolute button", has_text="Typed Card").first.click(timeout=10000)
    ann.get_by_role("button", name="Send offer").click()
    ann.wait_for_selector("text=Waiting for an answer")
    ann.get_by_test_id("cancel").click()
    ann.wait_for_selector("text=Answered offers")
    ok(server.offers[1]["status"] == "cancelled", f"[{n}] the sender can cancel an open offer")
    ok(not ann_err and not bo_err, f"[{n}] no page errors {ann_err + bo_err}")
    ann_b.close(); bo_b.close()

    # no friends yet / feature not on the server
    b, p, err = person(pw, Server(), 1, "ann", width, [])
    p.goto(args.site + "/trades")
    p.get_by_role("button", name="Log a trade").click()
    p.get_by_role("button", name="With a friend").click()
    p.wait_for_selector("[data-testid=no-friends]", timeout=5000)
    ok(p.get_by_test_id("no-friends").count() == 1, f"[{n}] no friends: says how to invite one")
    b.close()
    b, p, err = person(pw, Server(), 1, "ann", width, FRIENDS_ANN, available=False)
    p.goto(args.site + "/trades")
    p.get_by_role("button", name="Log a trade").click()
    ok(p.get_by_role("button", name="With a friend").count() == 0 and p.get_by_label("Trade date").count() == 1, f"[{n}] before the database change the choice is hidden and the old form works")
    b.close()
    pw.stop()


for w in (390, 1280):
    run(w)
print("ALL PASSED" if not fails else f"FAILED {len(fails)}")
sys.exit(1 if fails else 0)
