"""Fixes from the 2026-12-28 bug hunt (docs/learning/bug-hunt-1228.md), on the real schema and a FRESH worker (nothing remembered in memory).
One class per finding."""
import os
import sys
import unittest
from unittest import mock

import bcrypt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
import real_schema  # noqa: E402

DB = real_schema.Db()
q = DB.q
ANN, BO = 1, 2


def setUpModule():
    DB.up()


def tearDownModule():
    DB.down()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        if DB.cfg is None:
            self.skipTest("mysqld is not installed")
        for t in ("sold", "trade_items", "trades", "collection", "price_history", "products", "users"):
            q(f"DELETE FROM {t}")
        h = bcrypt.hashpw(b"pw-123456", bcrypt.gensalt(4)).decode()
        for i, n in ((ANN, "ann"), (BO, "bo")):
            q("INSERT INTO users (id, username, email, password_hash) VALUES (%s,%s,%s,%s)", (i, n, f"{n}@x.com", h))
        self.app.db_config.clear()
        self.app.db_config.update(DB.cfg)
        self.app._PAID_NULLABLE = False
        users = {i: self.app.User(i, n, f"{n}@x.com") for i, n in ((ANN, "ann"), (BO, "bo"))}
        p = mock.patch.object(self.app, "load_user", side_effect=lambda uid: users.get(int(uid)))
        p.start()
        self.addCleanup(p.stop)
        self.clients = {}
        q("INSERT INTO products (id, user_id, on_watchlist, name, set_name, poketrace_id) VALUES (10, %s, 0, 'Annmon', 'Set', 'pt-ann')", (ANN,))
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid) VALUES (20, %s, 10, 1, 5.00)", (ANN,))

    def client(self, uid):
        if uid not in self.clients:
            c = self.app.app.test_client()
            with c.session_transaction() as s:
                s["_user_id"] = str(uid)
                s["_fresh"] = True
            self.clients[uid] = c
        return self.clients[uid]


class SalePriceTest(Base):
    """Finding 2: the sale price must be a number of 0 or more (a comma is a decimal sign); blank is asked for, never turned into 0."""

    def sell(self, price, who=ANN):
        r = self.client(who).post("/mark-sold/20", json={"sale_price": price, "platform": "eBay", "notes": ""})
        return r.status_code, r.get_json()

    def assert_refused(self, price, words):
        s, j = self.sell(price)
        self.assertEqual(s, 400, (price, s, j))
        self.assertFalse(j["success"])
        self.assertIn(words, j["error"], (price, j))
        self.assertEqual(q("SELECT COUNT(*) n FROM collection WHERE id=20")[0]["n"], 1, "the card must stay in the collection")
        self.assertEqual(q("SELECT COUNT(*) n FROM sold")[0]["n"], 0, "nothing may be recorded as sold")

    def test_blank_or_missing_price_is_asked_for(self):
        for p in ("", "  ", None):
            self.assert_refused(p, "Enter the price")

    def test_not_a_number(self):
        for p in ("abc", "12.5.1", "1e3x", "12 dollars", "-0.01", "1,25,0", [], {}):
            self.assert_refused(p, "must be a number")
        self.assert_refused(True, "Enter the price")          # true/false is not a price

    def test_negative_or_huge(self):
        for p in (-5, 1e9, "1000000.01", float("inf"), float("nan")):
            self.assert_refused(p, "between $0 and $1,000,000")

    def test_zero_is_allowed_and_a_comma_is_a_decimal_sign(self):
        s, j = self.sell(0)
        self.assertEqual((s, j["success"]), (200, True))
        self.assertEqual(float(q("SELECT sale_price FROM sold")[0]["sale_price"]), 0.0)
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid) VALUES (20, %s, 10, 1, 5.00)", (ANN,))
        q("DELETE FROM sold")
        s, j = self.sell("12,5")
        self.assertEqual((s, j["success"]), (200, True), j)
        self.assertEqual(float(q("SELECT sale_price FROM sold")[0]["sale_price"]), 12.5)
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid) VALUES (20, %s, 10, 1, 5.00)", (ANN,))
        q("DELETE FROM sold")
        s, j = self.sell("1,250")
        self.assertEqual((s, j["success"]), (200, True), j)
        self.assertEqual(float(q("SELECT sale_price FROM sold")[0]["sale_price"]), 1250.0, "1,250 is one thousand two hundred fifty")

    def test_not_found_is_a_404_not_a_success(self):
        s, j = self.sell(5, who=BO)
        self.assertEqual(s, 404, j)
        self.assertEqual(q("SELECT COUNT(*) n FROM collection WHERE id=20")[0]["n"], 1)


class SellStackTest(Base):
    """fix/sell-stack: sell N of a stack. Each sold copy is its own sold row at the price per card; the rest stays with its price paid; one transaction."""

    def stack(self, qty=3, paid=7.25):
        q("DELETE FROM collection")
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid, card_condition) VALUES (20, %s, 10, %s, %s, 'LIGHTLY_PLAYED')", (ANN, qty, paid))

    def sell(self, who=ANN, **body):
        r = self.client(who).post("/mark-sold/20", json={"sale_price": "10", "platform": "eBay", **body})
        return r.status_code, r.get_json()

    def test_sell_some_keeps_the_rest_with_its_price_paid(self):
        self.stack(3, 7.25)
        s, j = self.sell(quantity=2)
        self.assertEqual((s, j["success"], j["sold"], j["left"]), (200, True, 2, 1), j)
        rows = q("SELECT sale_price FROM sold")
        self.assertEqual([float(r["sale_price"]) for r in rows], [10.0, 10.0], "each copy is its own sold row at the price per card")
        left = q("SELECT quantity, price_paid, card_condition FROM collection WHERE id=20")[0]
        self.assertEqual((left["quantity"], float(left["price_paid"]), left["card_condition"]), (1, 7.25, "LIGHTLY_PLAYED"))

    def test_sell_all_removes_the_row(self):
        self.stack(2)
        s, j = self.sell(quantity=2)
        self.assertEqual((s, j["left"]), (200, 0), j)
        self.assertEqual(q("SELECT COUNT(*) n FROM collection WHERE id=20")[0]["n"], 1 - 1)
        self.assertEqual(q("SELECT COUNT(*) n FROM sold")[0]["n"], 2)

    def test_default_is_one_copy(self):
        self.stack(3)
        s, j = self.sell()
        self.assertEqual((s, j["sold"], j["left"]), (200, 1, 2), j)

    def test_more_than_you_have_or_nonsense_is_refused_and_nothing_changes(self):
        self.stack(2)
        for qty in (3, 0, -1, "x", 1.5, True, None, [2]):
            s, j = self.sell(quantity=qty) if qty is not None else self.sell(quantity="")
            self.assertEqual(s, 400, (qty, j))
            self.assertEqual(q("SELECT quantity FROM collection WHERE id=20")[0]["quantity"], 2)
            self.assertEqual(q("SELECT COUNT(*) n FROM sold")[0]["n"], 0)
        self.assertIn("You have 2", self.sell(quantity=3)[1]["error"])

    def test_nobody_else_can_sell_it_and_a_second_click_cannot_sell_it_again(self):
        self.stack(1)
        s, j = self.sell(who=BO, quantity=1)
        self.assertEqual(s, 404, j)
        self.assertEqual(q("SELECT COUNT(*) n FROM sold")[0]["n"], 0)
        self.assertEqual(self.sell(quantity=1)[0], 200)
        s, j = self.sell(quantity=1)
        self.assertEqual(s, 404, j)
        self.assertEqual(q("SELECT COUNT(*) n FROM sold")[0]["n"], 1, "the same copy is never sold twice")

    def test_two_at_the_same_moment_sell_each_copy_once(self):
        import threading
        self.stack(2)
        results = []

        def go():
            c = self.app.app.test_client()
            with c.session_transaction() as s:
                s["_user_id"] = str(ANN)
                s["_fresh"] = True
            results.append(c.post("/mark-sold/20", json={"sale_price": "5", "quantity": 2}).status_code)

        ts = [threading.Thread(target=go) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(results), [200, 404], results)
        self.assertEqual(q("SELECT COUNT(*) n FROM sold")[0]["n"], 2, "two copies, sold once")


class MoneyRuleTest(Base):
    """The same list of typed amounts as the page (tests/frontend/sale_price.mjs): page and server can never read a number differently."""

    def test_the_shared_cases(self):
        import json
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "money_cases.json")) as f:
            cases = json.load(f)["cases"]
        for text, want in cases:
            value, error = self.app.parse_sale_price(text) if text.strip() else (None, "blank")
            if want is None:
                self.assertIsNotNone(error, f"{text!r} must be refused, got {value}")
            else:
                self.assertIsNone(error, f"{text!r}: {error}")
                self.assertEqual(value, want, text)


class SaveCardMethodTest(Base):
    """Finding 6: /save-card-poketrace changes data, so a link on another site must not be able to trigger it. The pages use POST; GET only for a page that was
    already open before the change (the browser says Sec-Fetch-Site: same-origin or same-site). No PokeTrace call is made here (the id is refused or the key is missing)."""
    URL = "/save-card-poketrace/00000000-0000-0000-0000-000000000000"

    def test_get_from_another_site_or_with_no_header_is_refused(self):
        c = self.client(ANN)
        for headers in ({}, {"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "none"}):
            r = c.get(self.URL, headers=headers)
            self.assertEqual(r.status_code, 405, (headers, r.get_json()))

    def test_get_from_the_site_itself_and_post_get_through(self):
        c = self.client(ANN)
        for r in (c.get(self.URL, headers={"Sec-Fetch-Site": "same-origin"}), c.get(self.URL, headers={"Sec-Fetch-Site": "same-site"}), c.post(self.URL)):
            self.assertNotEqual(r.status_code, 405, r.get_json())

    def test_logged_out_is_still_refused(self):
        r = self.app.app.test_client().post(self.URL)
        self.assertIn(r.status_code, (401, 403, 302))


class DeleteTest(Base):
    """Finding 4: removing a card or a trade that is not there (or is not yours) says so with a 404, not success; the person's own still works."""

    def test_remove_from_collection(self):
        s = self.client(BO).delete("/remove-from-collection/20")
        self.assertEqual(s.status_code, 404, s.get_json())
        self.assertFalse(s.get_json()["success"])
        self.assertEqual(q("SELECT COUNT(*) n FROM collection WHERE id=20")[0]["n"], 1, "a stranger must not remove it")
        s = self.client(ANN).delete("/remove-from-collection/20")
        self.assertEqual((s.status_code, s.get_json()), (200, {"success": True}))
        s = self.client(ANN).delete("/remove-from-collection/20")          # a second click / another tab
        self.assertEqual(s.status_code, 404, s.get_json())

    def test_delete_trade(self):
        q("INSERT INTO trades (id, user_id, trade_date, gave_name, got_name) VALUES (40, %s, '2026-12-01', 'x', 'y')", (ANN,))
        s = self.client(BO).delete("/delete-trade/40")
        self.assertEqual(s.status_code, 404, s.get_json())
        self.assertEqual(q("SELECT COUNT(*) n FROM trades WHERE id=40")[0]["n"], 1)
        s = self.client(ANN).delete("/delete-trade/40")
        self.assertEqual((s.status_code, s.get_json()), (200, {"success": True}))
        s = self.client(ANN).delete("/delete-trade/40")
        self.assertEqual(s.status_code, 404, s.get_json())


if __name__ == "__main__":
    unittest.main()
