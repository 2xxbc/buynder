"""A fake Buynder API for browser tests. Playwright hands it every request the page makes to the dev API
(http://localhost:5051), so nothing reaches the real API, MySQL or PokeTrace.

Public routes answer with fixtures recorded once from the live API (fixtures/*.json). Logged-in routes
answer from a small in-memory user (`FakeApi(logged_in=True)`), whose actions (add, remove, ...) change
that state like the real API would. Anything not handled is answered with {} and listed in `unmocked`,
so a test can fail on routes the fake doesn't know yet.
"""
import json
import os
import re
from urllib.parse import unquote, urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
API_ORIGIN = "http://localhost:5051"


def fixture(name):
    with open(os.path.join(HERE, "fixtures", f"{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def _cards():
    """A few real cards from the recorded lists, to fill the fake user's watchlist and collection."""
    return (fixture("new-set")["cards"] + fixture("discovery")["gainers"])[:6]


class FakeApi:
    def __init__(self, logged_in=False, empty=False):
        self.user = {"id": 1, "username": "tester", "email": "tester@example.com", "alerts_enabled": True} if logged_in else None
        self.unmocked, self.calls = [], []
        cards = [] if empty else _cards()
        self.watchlist = [{"id": 100 + i, "name": c["name"], "set_name": c["set_name"], "image_url": c["image_url"],
                           "poketrace_id": c["poketrace_id"], "latest_price": c["price"]}
                          for i, c in enumerate(cards[:4])]
        self.collection = [{"collection_id": 200 + i, "quantity": 1 + i % 2, "price_paid": (round(c["price"] * 0.8, 2) if i != 2 else None),
                            "priority": 0, "card_condition": ["NEAR_MINT", "LIGHTLY_PLAYED", "MODERATELY_PLAYED"][i % 3], "date_added": "2026-11-0%dT12:00:00" % (i + 1),
                            "product_id": 100 + i, "name": c["name"], "set_name": c["set_name"], "image_url": c["image_url"],
                            "poketrace_id": c["poketrace_id"], "current_price": c["price"]}
                           for i, c in enumerate(cards[:5])]
        self.sold = [] if empty else [{"sold_id": 300, "name": cards[5]["name"], "set_name": cards[5]["set_name"],
                                       "image_url": cards[5]["image_url"], "quantity": 1, "price_paid": 10.0,
                                       "sale_price": 25.0, "profit": 15.0, "sold_at": "2026-11-20T10:00:00", "product_id": 105,
                                       "poketrace_id": cards[5]["poketrace_id"]}]
        self.handlers = []                      # extra (method, regex, fn) added by a test
        self.next_id = 900

    # ------------------------------------------------------------------ dispatch
    def handle(self, route, request):
        url = urlparse(request.url)
        path, method = unquote(url.path), request.method
        try:
            body = json.loads(request.post_data) if request.post_data else {}
        except (ValueError, TypeError):
            body = {}
        self.calls.append((method, path))
        status, data = self.answer(method, path, body, url.query)
        route.fulfill(status=status, content_type="application/json", body=json.dumps(data),
                      headers={"Access-Control-Allow-Origin": request.headers.get("origin", "http://localhost:5173"),
                               "Access-Control-Allow-Credentials": "true",
                               "Access-Control-Allow-Headers": "Content-Type",
                               "Access-Control-Allow-Methods": "GET, POST, DELETE, PUT, OPTIONS"})

    def answer(self, method, path, body, query):
        if method == "OPTIONS":
            return 200, {}
        for m, pattern, fn in self.handlers:
            match = re.fullmatch(pattern, path)
            if m == method and match:
                return fn(self, body, *match.groups())
        for m, pattern, name in ROUTES:
            match = re.fullmatch(pattern, path)
            if m == method and match:
                return getattr(self, name)(body, *match.groups())
        self.unmocked.append(f"{method} {path}")
        return 200, {}

    def need_login(self):
        return None if self.user else (401, {"error": "Login required"})

    # ------------------------------------------------------------------ public
    def home(self, body):
        return 200, {"message": "fake backend"}

    def me(self, body):
        return 200, {"user": self.user}

    def login(self, body):
        if body.get("password") == "wrong":
            return 401, {"error": "Invalid username or password"}
        self.user = {"id": 1, "username": body.get("username") or "tester", "email": "tester@example.com"}
        return 200, {"user": self.user}

    def signup(self, body):
        self.user = {"id": 1, "username": body.get("username") or "tester", "email": body.get("email")}
        return 200, {"success": True, "user": self.user}

    def logout(self, body):
        self.user = None
        return 200, {"ok": True}

    def discovery(self, body):
        return 200, fixture("discovery")

    def market_sets(self, body):
        return 200, fixture("market-sets")

    def new_set(self, body):
        return 200, fixture("new-set")

    def public_card(self, body, pid):
        card = fixture("public-card")
        card["poketrace_id"] = pid
        card["is_limited"] = self.user is None
        return 200, card

    def card_prices(self, body, pid):
        data = fixture("card-prices")
        data["tcgplayer"] = {"source": "TCGplayer", "market": 129.02, "low": 131.99, "mid": 194.14, "high": 749.99,
                             "printing": "Holofoil", "date": "2026-12-02", "url": "https://www.tcgplayer.com/product/714372",
                             "printings": [{"printing": "Holofoil", "market": 129.02}, {"printing": "Reverse Holofoil", "market": 98.5}]}
        return 200, data

    def pw_status(self, body):
        return 200, {"available": True}

    def search(self, body, query):
        cards = [c for c in fixture("discovery")["gainers"] + fixture("new-set")["cards"]
                 if query.split()[0].lower() in c["name"].lower()]
        return 200, {"results": [{"id": None, "poketrace_id": c["poketrace_id"], "name": c["name"],
                                  "set_name": c["set_name"], "card_number": c.get("card_number"),
                                  "image_url": c["image_url"], "price": c["price"]} for c in cards],
                     "next_cursor": None}

    # ------------------------------------------------------------------ logged in
    def all_cards(self, body):
        return self.need_login() or (200, {"cards": self.watchlist})

    def collection_get(self, body):
        if self.need_login():
            return self.need_login()
        paid = sum(i["price_paid"] * i["quantity"] for i in self.collection if i["price_paid"] is not None)
        value = sum(i["current_price"] * i["quantity"] for i in self.collection)
        priced = sum(i["current_price"] * i["quantity"] for i in self.collection if i["price_paid"] is not None)
        items = [dict(i, total_value=i["current_price"] * i["quantity"],
                      total_paid=None if i["price_paid"] is None else i["price_paid"] * i["quantity"],
                      profit_loss=None if i["price_paid"] is None else (i["current_price"] - i["price_paid"]) * i["quantity"])
                 for i in self.collection]
        return 200, {"items": items, "stats": {"total_paid": round(paid, 2), "total_value": round(value, 2),
                                               "unrealized_pnl": round(priced - paid, 2),
                                               "unpriced_count": sum(1 for i in self.collection if i["price_paid"] is None),
                                               "zero_means_unknown": False}}

    def portfolio(self, body):
        if self.need_login():
            return self.need_login()
        stats = self.collection_get(body)[1]["stats"]
        realized = sum(s["profit"] for s in self.sold)
        return 200, {"binder_worth": stats["total_value"], "total_paid": stats["total_paid"],
                     "unrealized_pnl": stats["unrealized_pnl"], "total_sold": sum(s["sale_price"] for s in self.sold),
                     "realized_pnl": realized, "total_pnl": round(stats["unrealized_pnl"] + realized, 2),
                     "unpriced_count": stats["unpriced_count"], "biggest_gainer": None, "biggest_loser": None}

    def sold_get(self, body):
        return self.need_login() or (200, {"items": self.sold, "stats": {"total_sold": sum(s["sale_price"] for s in self.sold),
                                                                          "count": len(self.sold)}})

    def trades(self, body):
        return self.need_login() or (200, {"trades": []})

    def my_shares(self, body):
        return self.need_login() or (200, {"shares": []})

    def weekly_latest(self, body):
        # asked by the home page's teaser: no edition yet (weekly_flow.py brings its own)
        return 200, {"edition": None}

    def offers_count(self, body):
        # asked by the header on every page since friend trades (App.jsx): none waiting
        return self.need_login() or (200, {"incoming_open": 0})

    def offers_list(self, body):
        return self.need_login() or (200, {"available": True, "offers": []})

    def sealed_holdings(self, body):
        return self.need_login() or (200, {"available": True, "items": [], "stats": {"total_paid": 0, "total_value": 0, "unrealized_pnl": 0,
                                                                                     "unpriced_count": 0, "no_price_count": 0}})

    def shared_with_me(self, body):
        return self.need_login() or (200, {"shared": []})

    def price_history(self, body, pid):
        return 200, {"history": fixture("public-card")["history"]}

    def signal(self, body, pid):
        return 200, {"signal": None}

    def alerts(self, body, pid):
        return 200, {"alerts": []}

    def save_card(self, body, pid):
        if self.need_login():
            return self.need_login()
        self.next_id += 1
        return 200, {"success": True, "id": self.next_id, "product_id": self.next_id, "message": "saved"}

    def add_to_collection(self, body, pid):
        if self.need_login():
            return self.need_login()
        self.next_id += 1
        self.collection.insert(0, {"collection_id": self.next_id, "quantity": int(body.get("quantity") or 1),
                                   "price_paid": body.get("price_paid"), "priority": 0,
                                   "card_condition": body.get("condition") or "NEAR_MINT", "date_added": "2026-12-03T12:00:00",
                                   "product_id": int(pid), "name": "Added card", "set_name": "Test set",
                                   "image_url": "", "poketrace_id": None, "current_price": 1.0})
        return 200, {"success": True, "message": "Added to collection"}

    def remove_from_collection(self, body, cid):
        self.collection = [i for i in self.collection if i["collection_id"] != int(cid)]
        return 200, {"message": "removed"}

    # ---- friends
    def friends_state(self):
        if not hasattr(self, "_friends"):
            self._friends = {"friends": [{"id": 2, "username": "bob", "since": "2026-11-20T10:00:00",
                                          "shares_collection": True, "shares_watchlist": False}],
                             "mine": {"share_collection": False, "share_watchlist": False}, "available": True,
                             "invites": [{"id": 1, "token": "a" * 32, "state": "active", "expires_at": "2026-12-10T10:00:00", "uses": 1, "max_uses": 5}]}
        return self._friends

    def friends_get(self, body):
        if self.need_login():
            return self.need_login()
        st = self.friends_state()
        return 200, {k: st[k] for k in ("friends", "mine", "available")}

    def invites_get(self, body):
        return self.need_login() or (200, {"invites": self.friends_state()["invites"]})

    def invites_post(self, body):
        if self.need_login():
            return self.need_login()
        st = self.friends_state()
        st["invites"].insert(0, {"id": 50 + len(st["invites"]), "token": "b" * 32, "state": "active",
                                 "expires_at": "2026-12-10T10:00:00", "uses": 0, "max_uses": 5})
        return 200, {"success": True, "token": "b" * 32}

    def invite_revoke(self, body, iid):
        for i in self.friends_state()["invites"]:
            if i["id"] == int(iid):
                i["state"] = "off"
        return 200, {"success": True}

    def invite_public(self, body, token):
        if token == "a" * 32:
            return 200, {"valid": True, "inviter": "alice"}
        return 200, {"valid": False, "error": "This invite link isn't valid any more. It may have expired or been turned off."}

    def invite_accept(self, body):
        if self.need_login():
            return self.need_login()
        self.accepted = body.get("token")
        return 200, {"success": True, "friend": "alice"}

    def friend_requests_get(self, body):
        return 200, {"available": False, "incoming": [], "outgoing": [], "blocked": []}

    def friend_requests_count(self, body):
        return 200, {"incoming": 0}

    def friends_sharing(self, body):
        self.friends_state()["mine"] = {"share_collection": body["share_collection"], "share_watchlist": body["share_watchlist"]}
        return 200, {"success": True}

    def friend_remove(self, body, fid):
        st = self.friends_state()
        st["friends"] = [f for f in st["friends"] if f["id"] != int(fid)]
        return 200, {"success": True}

    def friend_collection(self, body, fid):
        cards = _cards()[:3]
        return 200, {"username": "bob", "total_value": 300.0, "no_price_count": 1,
                     "items": [{"name": c["name"], "set_name": c["set_name"], "image_url": c["image_url"], "quantity": 1,
                                "card_condition": "NEAR_MINT", "current_price": c["price"], "total_value": c["price"]} for c in cards]}

    def friend_watchlist(self, body, fid):
        return 404, {"error": "Not available."}

    def bulk_update(self, body):
        if self.need_login():
            return self.need_login()
        ids = body.get("ids") or []
        n = 0
        for i in self.collection:
            if i["collection_id"] in ids:
                if "condition" in body:
                    i["card_condition"] = body["condition"]
                if "price_paid" in body:
                    i["price_paid"] = None if body["price_paid"] is None else float(body["price_paid"])
                n += 1
        return 200, {"success": True, "updated": n}

    def alerts_list(self, body):
        return self.need_login() or (200, {"alerts": [], "ready": True, "max": 50})

    def alerts_for_card(self, body, pid):
        return self.need_login() or (200, {"alerts": [], "ready": True})

    def alert_settings(self, body):
        return self.need_login() or (200, {"delivery": "both", "email_kind": "both", "email_min_pct": 0, "dm_problem": None,
                                           "discord": None, "discord_available": True, "email_available": False})

    def delete_account(self, body):
        if self.need_login():
            return self.need_login()
        if body.get("confirm") != "DELETE":
            return 400, {"error": "Type DELETE to confirm."}
        if body.get("password") != "right-pass":
            return 403, {"error": "That password isn't right."}
        self.user = None
        return 200, {"success": True, "deleted": {"collection": len(self.collection)}}

    def delete_card(self, body, pid):
        self.watchlist = [c for c in self.watchlist if c["id"] != int(pid)]
        return 200, {"message": "deleted"}


ROUTES = [
    ("GET", r"/friend-requests", "friend_requests_get"),
    ("GET", r"/friend-requests/count", "friend_requests_count"),
    ("GET", r"/", "home"),
    ("GET", r"/me", "me"),
    ("POST", r"/login", "login"),
    ("POST", r"/signup", "signup"),
    ("POST", r"/logout", "logout"),
    ("GET", r"/discovery", "discovery"),
    ("GET", r"/market-sets", "market_sets"),
    ("GET", r"/new-set", "new_set"),
    ("GET", r"/public-card/(.+)", "public_card"),
    ("GET", r"/card-prices/(.+)", "card_prices"),
    ("GET", r"/password-reset/status", "pw_status"),
    ("GET", r"/poketrace-search/(.+)", "search"),
    ("GET", r"/all-cards", "all_cards"),
    ("GET", r"/collection", "collection_get"),
    ("GET", r"/portfolio", "portfolio"),
    ("GET", r"/sold", "sold_get"),
    ("GET", r"/trades", "trades"),
    ("GET", r"/my-shares", "my_shares"),
    ("GET", r"/shared-with-me", "shared_with_me"),
    ("GET", r"/weekly/latest", "weekly_latest"),
    ("GET", r"/trade-offers/count", "offers_count"),
    ("GET", r"/trade-offers", "offers_list"),
    ("GET", r"/sealed/holdings", "sealed_holdings"),
    ("GET", r"/price-history/(\d+)", "price_history"),
    ("GET", r"/signal/(\d+)", "signal"),
    ("GET", r"/alerts/(\d+)", "alerts"),
    ("POST", r"/save-card-poketrace/(.+)", "save_card"),
    ("POST", r"/add-to-collection/(\d+)", "add_to_collection"),
    ("DELETE", r"/remove-from-collection/(\d+)", "remove_from_collection"),
    ("DELETE", r"/delete-card/(\d+)", "delete_card"),
    ("POST", r"/delete-account", "delete_account"),
    ("GET", r"/friends", "friends_get"),
    ("GET", r"/invites", "invites_get"),
    ("POST", r"/invites", "invites_post"),
    ("POST", r"/invites/(\d+)/revoke", "invite_revoke"),
    ("GET", r"/invite/([0-9a-f]+)", "invite_public"),
    ("POST", r"/invites/accept", "invite_accept"),
    ("POST", r"/friends/sharing", "friends_sharing"),
    ("DELETE", r"/friends/(\d+)", "friend_remove"),
    ("GET", r"/friends/(\d+)/collection", "friend_collection"),
    ("GET", r"/friends/(\d+)/watchlist", "friend_watchlist"),

    ("POST", r"/bulk-update-collection", "bulk_update"),

    ("GET", r"/alerts", "alerts_list"),
    ("GET", r"/alerts/(\d+)", "alerts_for_card"),
    ("GET", r"/alert-settings", "alert_settings"),
]
