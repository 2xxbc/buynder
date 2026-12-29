"""Ownership test: two accounts (ann = user 1 owns everything, bob = user 2 owns nothing) and a logged-out visitor go through EVERY route in app.url_map.
  - every route must have an entry below; a new route without one makes test_every_route_is_listed fail;
  - for each route that takes an id or changes something: bob and the visitor must not read it, change it or delete it, and ann's rows must be
    byte for byte the same afterwards;
  - nothing bob or the visitor gets back may hold ann's email, a password hash or a secret token;
  - no log line may hold an email, an address, a token or a password.
Real throwaway MySQL, fake sender, no real accounts.   Run:  python -m unittest tests.test_ownership"""
import logging
import os
import re
import sys
import unittest
from unittest import mock

import bcrypt
import mysql.connector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
import real_schema  # noqa: E402

DB = real_schema.Db()
q = DB.q
BASE = "https://buyndermarket.com"
PW = "ann's long password"
PW_HASH = bcrypt.hashpw(PW.encode(), bcrypt.gensalt(4)).decode()
ANN_EMAIL = "ann-private@example.com"
SHARE_TOKEN = "S" * 40
INVITE_TOKEN = "I" * 32
UNSUB_TOKEN = "U" * 43
NAME = "A-SECRET-CARD"
SECRETS = [ANN_EMAIL, "$2b$", SHARE_TOKEN, INVITE_TOKEN, UNSUB_TOKEN, NAME, "a-discord-name", "A-PRIVATE-NOTE"]
HIDE = "strict"       # must be refused (4xx) for bob and the visitor, and change nothing
SOFT = "soft"         # may answer 200 (nothing of ann's in it) but must change nothing of ann's
PUBLIC = "public"     # market data, login, signup, capability links (a secret link is the permission)
OWN = "own"           # only ever about the person logged in; bob sees only his own (nothing of ann's)


def setUpModule():
    DB.up()


def tearDownModule():
    DB.down()


# (METHOD, rule) -> (kind, path with real ids, json body)
R = {}


def add(method, rule, kind, path=None, body=None):
    R[(method, rule)] = (kind, path or rule, body)


# --- ann's ids (see seed)
P, C, T, SH, AL, SE, HO, GR, IV, FR, TO, SC = 11, 21, 31, 41, 51, 61, 71, 81, 91, 101, 111, 121
add("GET", "/", PUBLIC)
add("POST", "/add-to-collection/<int:product_id>", HIDE, f"/add-to-collection/{P}", {"quantity": 1, "card_condition": "NEAR_MINT"})
add("GET", "/admin/scans", HIDE)
add("GET", "/admin/scans/<int:scan_id>/photo", HIDE, f"/admin/scans/{SC}/photo")
add("GET", "/alert-settings", OWN)
add("POST", "/alert-settings", OWN, None, {"delivery": "off"})
add("GET", "/alerts", OWN)
add("GET", "/alerts/<int:product_id>", OWN, f"/alerts/{P}")
add("POST", "/alerts/retry-discord", OWN)
add("POST", "/alerts/unsubscribe/<token>", PUBLIC)
add("GET", "/all-cards", OWN)
add("POST", "/bulk-update-collection", SOFT, None, {"ids": [C], "quantity": 99, "price_paid": 99})
add("GET", "/card-prices/<path:poketrace_id>", PUBLIC, "/card-prices/pt-1")
add("GET", "/collection", OWN)
add("POST", "/confirm-email", PUBLIC)
add("GET", "/confirm-email/status", PUBLIC)
add("POST", "/create-alert/<int:product_id>", HIDE, f"/create-alert/{P}", {"rule": "below", "value": 5})
add("POST", "/create-share", OWN, None, {"expires": "7d"})
add("POST", "/delete-account", OWN, None, {"password": "x", "confirm": "DELETE"})
add("DELETE", "/delete-alert/<int:alert_id>", HIDE, f"/delete-alert/{AL}")
add("DELETE", "/delete-card/<int:product_id>", HIDE, f"/delete-card/{P}")
add("DELETE", "/delete-trade/<int:trade_id>", HIDE, f"/delete-trade/{T}")
add("GET", "/discord/callback", PUBLIC)
add("GET", "/discord/link", OWN)
add("POST", "/discord/unlink", OWN)
add("GET", "/discovery", PUBLIC)
add("POST", "/forgot-password", PUBLIC)
add("DELETE", "/friend-blocks/<int:user_id>", SOFT, "/friend-blocks/1")
add("GET", "/friend-requests", OWN)
add("POST", "/friend-requests", OWN, None, {"username": "nobody-here"})
for act in ("accept", "block", "cancel", "decline"):
    add("POST", f"/friend-requests/<int:request_id>/{act}", HIDE, f"/friend-requests/{FR}/{act}")
add("GET", "/friend-requests/count", OWN)
add("GET", "/friends", OWN)
add("DELETE", "/friends/<int:user_id>", SOFT, "/friends/1")
add("GET", "/friends/<int:user_id>/collection", HIDE, "/friends/1/collection")
add("GET", "/friends/<int:user_id>/watchlist", HIDE, "/friends/1/watchlist")
add("POST", "/friends/sharing", OWN, None, {"share_collection": False})
add("POST", "/grade-adjust", OWN)
add("POST", "/grade-check", OWN)
add("GET", "/grade-log", OWN)
add("POST", "/grade-log", OWN, None, {"card_name": "x"})
add("DELETE", "/grade-log/<int:entry_id>", HIDE, f"/grade-log/{GR}")
add("PUT", "/grade-log/<int:entry_id>", HIDE, f"/grade-log/{GR}", {"card_name": "taken over"})
add("POST", "/grade-photo", OWN)
add("GET", "/invite/<token>", PUBLIC, f"/invite/{INVITE_TOKEN}")
add("GET", "/invites", OWN)
add("POST", "/invites", OWN, None, {})
add("POST", "/invites/<int:invite_id>/revoke", HIDE, f"/invites/{IV}/revoke")
add("POST", "/invites/accept", PUBLIC)
add("POST", "/log-trade", OWN, None, {"gave": [], "got": []})
add("POST", "/login", PUBLIC)
add("POST", "/logout", OWN)
add("POST", "/logout-other-devices", OWN, None, {"password": "x"})
add("POST", "/change-password", OWN, None, {"current_password": "x", "new_password": "y"})
add("POST", "/mark-sold/<int:collection_id>", HIDE, f"/mark-sold/{C}", {"sold_price": 1, "quantity": 1})
add("GET", "/market-sets", PUBLIC)
add("GET", "/me", OWN)
add("GET", "/my-shares", OWN)
add("GET", "/new-set", PUBLIC)
add("GET", "/password-reset/status", PUBLIC)
add("GET", "/poketrace-search/<path:query>", PUBLIC, "/poketrace-search/pikachu")
add("GET", "/portfolio", OWN)
add("GET", "/price-history/<int:product_id>", SOFT, f"/price-history/{P}")
add("GET", "/public-card/<path:poketrace_id>", PUBLIC, "/public-card/pt-1")
add("DELETE", "/remove-from-collection/<int:collection_id>", HIDE, f"/remove-from-collection/{C}")
add("POST", "/resend-confirmation", OWN)
add("POST", "/reset-password", PUBLIC)
add("POST", "/revoke-share/<int:share_id>", HIDE, f"/revoke-share/{SH}")
add("GET", "/save-card-poketrace/<path:poketrace_id>", OWN, "/save-card-poketrace/pt-1")
add("POST", "/save-card-poketrace/<path:poketrace_id>", OWN, "/save-card-poketrace/pt-1", {})
add("POST", "/scan-card", OWN)
add("GET", "/sealed/<int:sealed_id>", PUBLIC, f"/sealed/{SE}")
add("GET", "/sealed/holdings", OWN)
add("POST", "/sealed/holdings", OWN, None, {"sealed_id": SE, "quantity": 1})
add("DELETE", "/sealed/holdings/<int:holding_id>", HIDE, f"/sealed/holdings/{HO}")
add("POST", "/sealed/holdings/<int:holding_id>", HIDE, f"/sealed/holdings/{HO}", {"quantity": 9})
add("GET", "/sealed/search", PUBLIC)
add("GET", "/sets/<slug>/cards", PUBLIC, "/sets/none/cards")
add("GET", "/sets/list", PUBLIC)
add("GET", "/share-viewers/<int:share_id>", HIDE, f"/share-viewers/{SH}")
add("GET", "/shared-with-me", OWN)
add("GET", "/shared/<token>", PUBLIC, f"/shared/{SHARE_TOKEN}")
add("GET", "/signal/<int:product_id>", SOFT, f"/signal/{P}")
add("POST", "/signup", PUBLIC)
add("GET", "/sold", OWN)
add("GET", "/trade-offers", OWN)
add("POST", "/trade-offers", OWN, None, {"to": "nobody-here"})
for act in ("accept", "cancel", "decline"):
    add("POST", f"/trade-offers/<int:offer_id>/{act}", HIDE, f"/trade-offers/{TO}/{act}")
add("GET", "/trade-offers/count", OWN)
add("GET", "/trades", OWN)
add("POST", "/update-price-paid/<int:collection_id>", HIDE, f"/update-price-paid/{C}", {"price_paid": 99})
add("GET", "/weekly/<slug>", PUBLIC, "/weekly/none")
add("GET", "/weekly/editions", PUBLIC)
add("GET", "/weekly/latest", PUBLIC)

WATCH = [("products", "id", [P]), ("collection", "id", [C]), ("trades", "id", [T]), ("trade_items", "trade_id", [T]), ("share_links", "id", [SH]),
         ("price_alerts", "id", [AL]), ("sealed_holdings", "id", [HO]), ("grade_checks", "id", [GR]), ("invite_links", "id", [IV]),
         ("friend_requests", "id", [FR]), ("trade_offers", "id", [TO]), ("scan_log", "id", [SC]), ("alert_settings", "user_id", [1]),
         ("discord_links", "user_id", [1]), ("friendships", "user_low", [1])]


def snapshot():
    out = {}
    for table, col, ids in WATCH:
        marks = ",".join(["%s"] * len(ids))
        out[table] = repr(q(f"SELECT * FROM {table} WHERE {col} IN ({marks}) ORDER BY 1", tuple(ids)))
    out["users"] = repr(q("SELECT id, username, email, password_hash, session_epoch FROM users WHERE id = 1"))
    return out


class Collect(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class Ownership(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()
        cls.sl = sys.modules["shared_limits"]

    def setUp(self):
        if DB.cfg is None:
            self.skipTest("mysqld is not installed")
        self.m.db_config.clear()
        self.m.db_config.update(DB.cfg)
        self.sl.configure(DB.cfg, "t")
        self.m.limiter.enabled = False
        patcher = mock.patch.object(self.m, "search_cards", lambda *a, **k: {"results": [], "total": 0, "next_cursor": None})   # no outside calls
        patcher.start()
        self.addCleanup(patcher.stop)
        for t in ("trade_offer_items", "trade_offers", "trade_items", "trades", "friend_requests", "friendships", "invite_links", "scan_log",
                  "alert_settings", "discord_links", "grade_checks", "sealed_holdings", "sealed_products", "price_alerts", "share_links", "collection",
                  "products", "password_resets", "users"):
            q(f"DELETE FROM {t}")
        q("INSERT INTO users (id, username, email, password_hash) VALUES (1,'ann',%s,%s),(2,'bob','bob@example.com',%s),(3,'cy','cy@example.com',%s)",
          (ANN_EMAIL, PW_HASH, PW_HASH, PW_HASH))
        q("INSERT INTO products (id, user_id, on_watchlist, name, poketrace_id) VALUES (%s,1,1,%s,'pt-ann')", (P, NAME))
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid, card_condition) VALUES (%s,1,%s,2,9.5,'NEAR_MINT')", (C, P))
        q("INSERT INTO trades (id, user_id, trade_date, notes) VALUES (%s,1,CURDATE(),'A-PRIVATE-NOTE')", (T,))
        q("INSERT INTO trade_items (trade_id, side, card_name, agreed_value) VALUES (%s,'gave',%s,5)", (T, NAME))
        q("INSERT INTO share_links (id, token, owner_id, active) VALUES (%s,%s,1,1)", (SH, SHARE_TOKEN))
        q("INSERT INTO price_alerts (id, user_id, product_id, `rule`, value) VALUES (%s,1,%s,'below',123.45)", (AL, P))
        q("INSERT INTO sealed_products (id, tcgplayer_id, name) VALUES (%s,1,'Some Box')", (SE,))
        q("INSERT INTO sealed_holdings (id, user_id, sealed_id, quantity) VALUES (%s,1,%s,1)", (HO, SE))
        q("INSERT INTO grade_checks (id, user_id, card_name, checked_on, our_grade, range_low, range_high, confidence, code_version, created_at, updated_at) "
          "VALUES (%s,1,%s,CURDATE(),9,8,10,0.5,'v',NOW(),NOW())", (GR, NAME))
        q("INSERT INTO invite_links (id, owner_id, token, created_at, expires_at) VALUES (%s,1,%s,NOW(),DATE_ADD(NOW(), INTERVAL 1 DAY))", (IV, INVITE_TOKEN))
        q("INSERT INTO friend_requests (id, from_user, to_user, state, created_at) VALUES (%s,1,3,'pending',NOW())", (FR,))
        q("INSERT INTO trade_offers (id, from_user, to_user, created_at) VALUES (%s,1,3,NOW())", (TO,))
        q("INSERT INTO scan_log (id, user_id, how, read_text) VALUES (%s,1,'photo','A-PRIVATE-NOTE')", (SC,))
        q("INSERT INTO alert_settings (user_id, unsubscribe_token) VALUES (1,%s)", (UNSUB_TOKEN,))
        q("INSERT INTO discord_links (user_id, discord_id, discord_username) VALUES (1,'123456789','a-discord-name')")
        q("INSERT INTO friendships (user_low, user_high, created_at) VALUES (1,3,NOW())")

    def as_user(self, who):
        c = self.m.app.test_client()
        if who:
            r = c.post("/login", json={"username": {1: "ann", 2: "bob"}[who], "password": PW}, base_url=BASE, environ_overrides={"REMOTE_ADDR": f"10.9.0.{who}"})
            self.assertEqual(r.status_code, 200)
        return c

    def call(self, c, method, path, body):
        kw = {"json": body} if body is not None else {}
        return c.open(path, method=method, base_url=BASE, environ_overrides={"REMOTE_ADDR": "10.9.9.9"}, **kw)

    # ------------------------------------------------------------------
    def test_every_route_is_listed(self):
        live = {(m, r.rule) for r in self.m.app.url_map.iter_rules() if r.endpoint != "static" for m in r.methods - {"HEAD", "OPTIONS"}}
        self.assertEqual(sorted(live - set(R)), [], "a route has no entry in tests/test_ownership.py: say who may use it and what it must not leak")
        self.assertEqual(sorted(set(R) - live), [], "an entry here has no route any more")

    def test_bob_and_a_visitor_cannot_read_change_or_delete_anns_things_or_see_her_secrets(self):
        handler = Collect()
        logging.getLogger().addHandler(handler)
        logging.getLogger().setLevel(logging.DEBUG)
        self.addCleanup(logging.getLogger().removeHandler, handler)
        before = snapshot()
        problems = []
        for who, label in ((2, "bob"), (0, "visitor")):
            c = self.as_user(who)
            for (method, rule), (kind, path, body) in sorted(R.items()):
                if rule in ("/logout", "/delete-account", "/logout-other-devices", "/change-password"):
                    continue                                    # these only ever act on the caller (tested in test_security_db)
                path_ = re.sub(r"<[^>]+>", "tok", path)
                r = self.call(c, method, path_, body)
                text = r.get_data(as_text=True)
                where = f"{label} {method} {path_} -> {r.status_code}"
                if r.status_code >= 500 and r.status_code != 503:
                    problems.append(f"{where}: crashed")
                if kind == HIDE and r.status_code < 400:
                    problems.append(f"{where}: should be refused")
                if kind in (HIDE, SOFT, OWN) or "/shared/" in path_:
                    for secret in SECRETS:
                        if secret in text and not (kind == PUBLIC):
                            problems.append(f"{where}: shows {secret[:12]!r}")
                if kind == PUBLIC and rule not in ("/shared/<token>", "/invite/<token>"):
                    for secret in (ANN_EMAIL, "$2b$"):
                        if secret in text:
                            problems.append(f"{where}: shows {secret!r}")
            after = snapshot()
            for k in before:
                if before[k] != after[k]:
                    problems.append(f"{label} changed ann's rows in {k}")
        self.assertEqual(problems, [])
        # capability links work for whoever holds them, but never show her email or hash
        c = self.as_user(0)
        for path in (f"/shared/{SHARE_TOKEN}", f"/invite/{INVITE_TOKEN}"):
            text = c.get(path, base_url=BASE).get_data(as_text=True)
            self.assertNotIn(ANN_EMAIL, text)
            self.assertNotIn("$2b$", text)
        # logs: no email, address, token or password
        log = "\n".join(handler.lines)
        for secret in (ANN_EMAIL, "bob@example.com", "10.9.9.9", "10.9.0.", SHARE_TOKEN, INVITE_TOKEN, UNSUB_TOKEN, PW, "$2b$"):
            self.assertNotIn(secret, log)

    def test_ann_can_use_her_own_things(self):
        c = self.as_user(1)
        self.assertEqual(self.call(c, "GET", "/collection", None).status_code, 200)
        self.assertIn(NAME, self.call(c, "GET", "/all-cards", None).get_data(as_text=True))
        self.assertEqual(self.call(c, "POST", f"/update-price-paid/{C}", {"price_paid": 12}).status_code, 200)
        self.assertEqual(self.call(c, "DELETE", f"/delete-card/{P}", None).status_code, 200)
        me = self.call(c, "GET", "/me", None).get_json()["user"]
        self.assertNotIn("password_hash", me)

    def test_no_route_hands_out_a_password_hash_or_someone_elses_email(self):
        c = self.as_user(2)
        for (method, rule), (kind, path, body) in sorted(R.items()):
            if method != "GET":
                continue
            text = self.call(c, method, re.sub(r"<[^>]+>", "tok", path), body).get_data(as_text=True)
            self.assertNotIn("password_hash", text, rule)
            self.assertNotIn(ANN_EMAIL, text, rule)
            self.assertNotIn("cy@example.com", text, rule)


if __name__ == "__main__":
    unittest.main()
