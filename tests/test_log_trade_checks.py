"""/log-trade (the trade log) on the real schema, fresh worker. Ownership: a card id sent by the browser must be one of MY saved cards (a stranger used to be able to
pull someone else's watchlist or collection card into his own collection by guessing ids, and read its name and picture). Then the input checks."""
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
        for t in ("trade_items", "trades", "collection", "price_history", "products", "users"):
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
        q("INSERT INTO products (id, user_id, on_watchlist, name, set_name, poketrace_id) VALUES (11, %s, 1, 'Annwatch', 'Set', 'pt-ann2')", (ANN,))
        q("INSERT INTO products (id, user_id, on_watchlist, name, set_name, poketrace_id) VALUES (12, %s, 0, 'Bomon', 'Set', 'pt-bo')", (BO,))
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid) VALUES (20, %s, 10, 2, 5.00)", (ANN,))
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid) VALUES (21, %s, 12, 1, 3.00)", (BO,))

    def client(self, uid):
        if uid not in self.clients:
            c = self.app.app.test_client()
            with c.session_transaction() as s:
                s["_user_id"] = str(uid)
                s["_fresh"] = True
            self.clients[uid] = c
        return self.clients[uid]

    def trade(self, who=BO, **body):
        r = self.client(who).post("/log-trade", json={"trade_date": "2026-12-01", **body})
        return r.status_code, r.get_json()

    def count(self, table, where):
        return q(f"SELECT COUNT(*) n FROM {table} WHERE {where}")[0]["n"]


class OwnershipTest(Base):
    def test_a_card_id_that_is_someone_elses_is_refused_and_nothing_is_written(self):
        for side in ("got", "gave"):
            s, j = self.trade(**{side: [{"product_id": 11, "name": "x", "agreed_value": 1}]})
            self.assertEqual(s, 400, (side, j))
            self.assertIn("not one of your saved cards", j["error"])
        self.assertEqual(self.count("trades", "user_id=2"), 0, "no trade may be written")
        self.assertEqual(self.count("collection", "user_id=2 AND product_id IN (10, 11)"), 0, "LEAK: someone else's card is in bo's collection")
        self.assertEqual(self.count("collection", "id=20"), 1, "ann's copy is untouched")

    def test_a_card_id_that_does_not_exist_or_is_not_a_number_is_refused(self):
        for pid in (99999, "abc", [1], {"a": 1}, -1):
            s, j = self.trade(got=[{"product_id": pid, "name": "x"}])
            self.assertEqual(s, 400, (pid, j))
        s, j = self.trade(got=["text"])
        self.assertEqual(s, 400, j)

    def test_my_own_cards_still_work_both_ways(self):
        s, j = self.trade(gave=[{"product_id": 12, "name": "Bomon", "agreed_value": 4, "collection_id": 21}], got=[])
        self.assertEqual((s, j["success"]), (200, True), j)
        self.assertEqual(self.count("collection", "id=21"), 0)
        s, j = self.trade(who=ANN, got=[{"product_id": 11, "name": "Annwatch", "agreed_value": 2}])
        self.assertEqual((s, j["success"]), (200, True), j)
        self.assertEqual(self.count("collection", "user_id=1 AND product_id=11"), 1)

    def test_old_product_with_no_owner_follows_the_collection_rule(self):
        q("INSERT INTO products (id, user_id, on_watchlist, name, set_name, poketrace_id) VALUES (13, NULL, 0, 'Old', 'Set', 'pt-old')")
        s, j = self.trade(got=[{"product_id": 13, "name": "Old"}])
        self.assertEqual(s, 400, j)                                  # not mine
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid) VALUES (22, %s, 13, 1, 1.00)", (BO,))
        s, j = self.trade(gave=[{"product_id": 13, "name": "Old"}])
        self.assertEqual((s, j["success"]), (200, True), j)          # in my collection

    def test_a_card_with_no_product_id_still_logs_by_name(self):
        s, j = self.trade(got=[{"name": "A card I typed", "agreed_value": 3}])
        self.assertEqual((s, j["success"]), (200, True), j)


if __name__ == "__main__":
    unittest.main()
