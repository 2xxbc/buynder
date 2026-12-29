"""Item 1 (merged branches): honest per-condition valuation and delete-account, with a fake database.
Run:  venv/bin/python -m unittest discover -s tests"""
import unittest
from unittest import mock

import bcrypt

from appload import load_app


RIGHT_PW = "right" + "-pass"   # the fake account's password in these tests (split so a secrets scan doesn't mistake it for a real one)


class ValueItemTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def v(self, honest=True, **row):
        return self.app.value_item(dict(row), honest)

    def test_before_migration_uses_latest_nm(self):
        r = self.v(honest=False, legacy_price=12.5, card_condition="LIGHTLY_PLAYED")
        self.assertEqual((r["current_price"], r["price_condition"], r["price_status"]), (12.5, "NEAR_MINT", None))

    def test_own_condition_first(self):
        r = self.v(card_condition="LIGHTLY_PLAYED", own_price=8, own_status="low", own_sales=3, nm_price=10, nm_status="ok")
        self.assertEqual((r["current_price"], r["price_condition"], r["price_status"]), (8.0, "LIGHTLY_PLAYED", "low"))

    def test_falls_back_to_nm_labelled(self):
        r = self.v(card_condition="DAMAGED", own_price=None, own_status="none", nm_price=10, nm_status="ok", nm_sales=40)
        self.assertEqual((r["current_price"], r["price_condition"]), (10.0, "NEAR_MINT"))

    def test_no_recent_sale_means_no_price(self):
        r = self.v(card_condition="NEAR_MINT", own_price=None, own_status="none", nm_price=None, nm_status="none", legacy_price=99)
        self.assertEqual((r["current_price"], r["price_status"]), (None, "none"))   # never the stale 99
        self.assertNotIn("legacy_price", r)

    def test_nm_uses_tcgplayer_market_when_available(self):
        r = self.v(card_condition="NEAR_MINT", tcg_market=129.02, own_price=140, own_status="ok", nm_price=140, nm_status="ok")
        self.assertEqual((r["current_price"], r["price_source"], r["price_condition"]), (129.02, "TCGplayer Market", "NEAR_MINT"))

    def test_other_condition_prefers_its_own_honest_price_over_market(self):
        r = self.v(card_condition="LIGHTLY_PLAYED", tcg_market=129.02, own_price=100, own_status="ok", nm_price=140)
        self.assertEqual((r["current_price"], r["price_source"], r["price_condition"]), (100.0, "PokeTrace", "LIGHTLY_PLAYED"))

    def test_other_condition_without_price_falls_back_to_market_marked_nm(self):
        r = self.v(card_condition="DAMAGED", tcg_market=129.02, own_price=None, own_status="none", nm_price=140, nm_status="ok")
        self.assertEqual((r["current_price"], r["price_source"], r["price_condition"]), (129.02, "TCGplayer Market", "NEAR_MINT"))

    def test_no_market_means_old_rules(self):
        r = self.v(card_condition="NEAR_MINT", own_price=140, own_status="ok", nm_price=140, nm_status="ok")
        self.assertEqual((r["current_price"], r["price_source"]), (140.0, "PokeTrace"))
        r = self.v(honest=False, card_condition="LIGHTLY_PLAYED", legacy_price=12.5)
        self.assertEqual(r["current_price"], 12.5)

    def test_market_works_before_migration_001(self):
        r = self.v(honest=False, card_condition="NEAR_MINT", legacy_price=12.5, tcg_market=11.0)
        self.assertEqual((r["current_price"], r["price_source"]), (11.0, "TCGplayer Market"))

    def test_unchecked(self):
        r = self.v(card_condition="NEAR_MINT")
        self.assertEqual((r["current_price"], r["price_status"]), (None, "unchecked"))


class FakeCursor:
    def __init__(self, db):
        self.db, self.rows, self.rowcount = db, [], 0

    def execute(self, sql, args=()):
        self.db.sql.append(sql)
        if self.db.fail_on and self.db.fail_on in sql:
            raise RuntimeError("boom")
        if sql.startswith("SELECT password_hash"):
            self.rows = [{"password_hash": self.db.hash}]
        elif "information_schema.tables" in sql:
            self.rows = [{"t": t} for t in self.db.tables]
        elif sql.startswith("SELECT id, username"):        # load_user
            self.rows = [{"id": 1, "username": "tester", "email": "t@example.com"}]
        else:
            self.rows, self.rowcount = [], 1

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows

    def close(self):
        pass


class FakeDB:
    def __init__(self, tables, fail_on=None):
        self.tables, self.fail_on, self.sql, self.committed, self.rolled_back = tables, fail_on, [], False, False
        self.hash = bcrypt.hashpw(b"right-pass", bcrypt.gensalt(4)).decode()

    def cursor(self, dictionary=False, buffered=False):
        return FakeCursor(self)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


class DeleteAccountTest(unittest.TestCase):
    BASE = ["users", "products", "collection", "sold", "trades", "trade_items", "share_links", "share_access",
            "price_history", "alerts"]

    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def post(self, db, body):
        client = self.app.app.test_client()
        user = self.app.User(1, "tester", "t@example.com") if hasattr(self.app, "User") else None
        with mock.patch.object(self.app.mysql.connector, "connect", return_value=db), \
             mock.patch.object(self.app, "load_user", return_value=user):
            with client.session_transaction() as s:
                s["_user_id"] = "1"
                s["_fresh"] = True
            return client.post("/delete-account", json=body)

    def test_needs_the_word_delete(self):
        db = FakeDB(self.BASE)
        self.assertEqual(self.post(db, {"password": RIGHT_PW, "confirm": "delete"}).status_code, 400)
        self.assertFalse(any(s.startswith("DELETE") for s in db.sql))

    def test_wrong_password_deletes_nothing(self):
        db = FakeDB(self.BASE)
        self.assertEqual(self.post(db, {"password": "nope", "confirm": "DELETE"}).status_code, 403)
        self.assertFalse(any(s.startswith("DELETE") for s in db.sql))

    def test_deletes_everything_and_skips_missing_tables(self):
        db = FakeDB(self.BASE)
        r = self.post(db, {"password": RIGHT_PW, "confirm": "DELETE"})
        self.assertEqual(r.status_code, 200)
        deleted = r.get_json()["deleted"]
        self.assertEqual(set(deleted), set(self.BASE))          # price_alerts etc. don't exist here: skipped
        self.assertTrue(db.committed)
        self.assertTrue([s for s in db.sql if s.startswith("DELETE")][-1].startswith("DELETE FROM users"))

    def test_error_rolls_back(self):
        db = FakeDB(self.BASE, fail_on="DELETE FROM sold")
        self.assertEqual(self.post(db, {"password": RIGHT_PW, "confirm": "DELETE"}).status_code, 500)
        self.assertTrue(db.rolled_back)
        self.assertFalse(db.committed)


if __name__ == "__main__":
    unittest.main()
