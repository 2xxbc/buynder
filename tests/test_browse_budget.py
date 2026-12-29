"""The daily browsing budget (browse_budget.py) on the real app with a throwaway MySQL. Nothing leaves this computer."""
import os
import re
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
import real_schema  # noqa: E402

DB = real_schema.Db()
q = DB.q
CARDS = 600


def setUpModule():
    DB.up()
    if DB.cfg is None:
        return
    for i in range(CARDS):
        q("INSERT INTO market_cards (poketrace_id, name, set_slug, set_name, card_number, avg, sale_count) VALUES (%s,%s,%s,%s,%s,%s,%s)",
          (f"card-{i:04d}", f"Card {i}", "big", "Big Set", f"{i:04d}/600", 5, 1))
    q("INSERT INTO users (id, username, email, password_hash) VALUES (5, 'ash', 'a@example.com', 'x')")
    for i in range(60):
        q("INSERT INTO sealed_products (tcgplayer_id, name, set_slug, set_name, family, price) VALUES (%s,%s,%s,%s,%s,%s)",
          (1000 + i, f"Box {i:02d}", "big", "Big Set", "box", 100))


def tearDownModule():
    DB.down()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()
        cls.bb = sys.modules["browse_budget"]
        cls.sl = sys.modules["shared_limits"]

    def setUp(self):
        if DB.cfg is None:
            self.skipTest("mysqld is not installed")
        self.app.db_config.clear()
        self.app.db_config.update(DB.cfg)
        self.sl.configure(DB.cfg, "test-secret")
        self.app.limiter.enabled = True
        self.app.limiter.reset()
        q("DELETE FROM rate_counters")
        self.addCleanup(setattr, self.app.limiter, "enabled", False)

    def budget(self, n):
        p = mock.patch.object(self.bb, "DAILY", n)
        p.start()
        self.addCleanup(p.stop)

    def get(self, path, visitor="203.0.113.7", client=None, remote="127.0.0.1"):
        """A request as the public tunnel makes it (visitor=None: a direct request from `remote`)."""
        headers = {"CF-Connecting-IP": visitor} if visitor else {}
        base = "https://buyndermarket.com" if visitor else "http://10.9.8.7:5050"
        return (client or self.app.app.test_client()).get(path, headers=headers, base_url=base, environ_overrides={"REMOTE_ADDR": remote})

    def page(self, n, **kw):
        return self.get(f"/sets/big/cards?limit=48&offset={48 * n}", **kw)

    def member(self):
        client = self.app.app.test_client()
        with client.session_transaction(base_url="https://buyndermarket.com") as s:
            s["_user_id"], s["_fresh"] = "5", True
        return client


class Budget(Base):
    def test_cards_are_counted_and_the_next_page_is_refused_with_a_message(self):
        self.budget(100)
        self.assertEqual([self.page(n).status_code for n in range(3)], [200, 200, 429])     # 48 + 48, then over 100
        r = self.page(3)
        body = r.get_json()
        self.assertEqual((r.status_code, body["code"], body["login"]), (429, "browse_limit", True))
        self.assertIn("Log in", body["error"])
        self.assertGreater(int(r.headers["Retry-After"]), 80000)
        self.assertNotIn("cards", body)

    def test_copying_a_list_stops_at_the_budget(self):
        self.budget(200)
        got = set()
        for n in range(20):
            r = self.page(n)
            got.update(c["id"] for c in r.get_json().get("cards", []))
        self.assertEqual(len(got), 192)

    def test_one_budget_across_routes(self):
        self.budget(100)
        self.assertEqual(self.page(0).status_code, 200)                                     # 48
        self.assertEqual(self.get("/sealed/search?set=big").status_code, 200)               # + 40 = 88
        self.assertEqual(self.get("/sealed/search?q=box&limit=11").status_code, 200)         # + 11 = 99
        self.assertEqual(self.get("/sealed/1").status_code, 200)                            # + 1 = 100
        for path in ("/sealed/2", "/discovery", "/new-set", "/sets/big/cards?offset=96", "/sealed/search?q=box+2"):
            r = self.get(path)
            if path in ("/discovery", "/new-set") and r.status_code == 200:
                self.fail(path + " was served after the budget was used up")
            self.assertEqual(r.status_code, 429, path)
        self.assertEqual(self.get("/sets/list").status_code, 200)                            # names of sets stay open

    def test_the_same_page_again_is_free_even_after_the_budget_is_gone(self):
        self.budget(100)
        for _ in range(10):
            self.assertEqual(self.page(0).status_code, 200)
        self.assertEqual(self.page(1).status_code, 200)
        self.assertEqual(self.page(2).status_code, 429)
        self.assertEqual(self.page(2).status_code, 429)                                      # a refused page is not "seen"
        self.assertEqual(self.page(0).status_code, 200)                                      # going back still works

    def test_a_used_up_budget_is_refused_before_pokemon_price_requests_are_made(self):
        self.budget(48)
        self.assertEqual(self.page(0).status_code, 200)
        with mock.patch.object(self.app.requests, "get") as sent, mock.patch.dict(os.environ, {"POKETRACE_API_KEY": "x"}):
            for path in ("/card-prices/abc", "/public-card/abc", "/poketrace-search/pikachu"):
                self.assertEqual(self.get(path).status_code, 429, path)
        sent.assert_not_called()

    def test_ipv6_is_counted_per_64(self):
        self.budget(48)
        self.assertEqual(self.page(0, visitor="2001:db8:1:2::1").status_code, 200)
        self.assertEqual(self.page(1, visitor="2001:db8:1:2:aaaa::9").status_code, 429)
        self.assertEqual(self.page(1, visitor="2001:db8:1:3::1").status_code, 200)

    def test_members_are_counted_by_account(self):
        self.budget(48)
        self.assertEqual(self.page(0).status_code, 200)
        self.assertEqual(self.page(1).status_code, 429)                                      # the venue's visitors are out
        client = self.member()
        self.assertEqual(self.page(1, client=client).status_code, 200)                       # a member there is not
        r = self.page(2, client=client, visitor="198.51.100.4")                              # and keeps their count elsewhere
        self.assertEqual((r.status_code, r.get_json()["login"]), (429, False))

    def test_more_accounts_on_one_address_do_not_multiply_what_it_can_copy(self):
        self.budget(96)
        with mock.patch.object(self.bb, "NET_DAILY", 144):
            self.assertEqual([self.page(0).status_code, self.page(1).status_code], [200, 200])    # the visitor's 96
            client = self.member()
            self.assertEqual(self.page(2, client=client).status_code, 200)                        # 144 for this address
            r = self.page(3, client=client)
            self.assertEqual((r.status_code, r.get_json()["login"]), (429, False))
            self.assertIn("connection", r.get_json()["error"])
            self.assertIn("connection", self.page(3).get_json()["error"])                          # logging in is not suggested
            self.assertNotIn("Log in", self.page(3).get_json()["error"])
            self.assertEqual(self.page(3, client=client, visitor="198.51.100.4").status_code, 200)

    def test_home_and_this_computer_are_never_counted(self):
        self.budget(1)
        with mock.patch.object(self.bb, "_HOME_NETS", self.bb._HOME_NETS + [__import__("ipaddress").ip_network("10.9.8.0/24")]):
            for remote in ("127.0.0.1", "10.9.8.55", "100.101.102.103"):
                for n in range(3):
                    self.assertEqual(self.page(n, visitor=None, remote=remote).status_code, 200, remote)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM rate_counters WHERE hits > 1 AND hits < 100")[0]["n"], 0)

    def test_a_private_looking_visitor_address_through_the_tunnel_is_still_counted(self):
        self.budget(48)
        self.assertEqual(self.page(0, visitor="127.0.0.1").status_code, 200)
        self.assertEqual(self.page(1, visitor="127.0.0.1").status_code, 429)

    def test_the_counts_are_in_the_database_so_workers_share_them(self):
        self.budget(100)
        self.page(0)
        self.assertEqual(self.sl.SharedStorage().get("browse/203.0.113.7"), 48)              # another worker sees it
        rows = q("SELECT key_hash FROM rate_counters")
        self.assertNotIn("203.0.113.7", repr(rows))

    def test_expired_rows_are_cleaned_up_and_live_ones_stay(self):
        now = int(__import__("time").time())
        for key, ends in (("browse-seen/203.0.113.1//sets/old", now - 7200), ("browse/203.0.113.1", now - 7200),
                          ("browse-seen/203.0.113.2//sets/new", now + 7200)):
            q("INSERT INTO rate_counters (key_hash, hits, expires_at) VALUES (%s, 1, %s)", (self.sl.key_hash(key), ends))
        with mock.patch.object(self.sl.random, "random", return_value=0.0):     # the clean-up runs on 2 counts in 100
            self.assertEqual(self.page(0).status_code, 200)
        left = {r["key_hash"] for r in q("SELECT key_hash FROM rate_counters")}
        self.assertNotIn(self.sl.key_hash("browse-seen/203.0.113.1//sets/old"), left)
        self.assertNotIn(self.sl.key_hash("browse/203.0.113.1"), left)
        self.assertIn(self.sl.key_hash("browse-seen/203.0.113.2//sets/new"), left)


class Pages(Base):
    def test_no_page_is_larger_than_48(self):
        self.assertEqual(len(self.get("/sets/big/cards?limit=100000").get_json()["cards"]), 48)
        first = self.get("/sealed/search?set=big&limit=100").get_json()
        rest = self.get("/sealed/search?set=big&limit=48&offset=48").get_json()
        self.assertEqual((len(first["results"]), first["has_more"], len(rest["results"]), rest["has_more"]), (48, True, 12, False))
        self.assertEqual(len({p["id"] for p in first["results"] + rest["results"]}), 60)


class EveryOpenRouteIsAccountedFor(unittest.TestCase):
    def test_a_new_route_without_login_must_be_listed(self):
        app = load_app()
        bb = sys.modules["browse_budget"]
        client = app.app.test_client()
        endpoints = set()
        app.app.config["PROPAGATE_EXCEPTIONS"] = False
        with mock.patch.object(app.mysql.connector, "connect", side_effect=app.mysql.connector.Error("no database here")), \
             mock.patch.object(app.app.logger, "disabled", True):
            for rule in app.app.url_map.iter_rules():
                if "GET" not in rule.methods:
                    continue
                url = re.sub(r"<[^>]+>", "abc", re.sub(r"<int:[^>]+>", "1", rule.rule))
                if client.get(url).status_code != 401:
                    endpoints.add(rule.endpoint)
        self.assertEqual(endpoints - set(bb.COUNTED) - set(bb.NOT_COUNTED), set())
        self.assertEqual(set(bb.COUNTED) - {r.endpoint for r in app.app.url_map.iter_rules()}, set())


if __name__ == "__main__":
    unittest.main()
