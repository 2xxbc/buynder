"""POST /add-to-collection/<id> with a fake database. Run: venv/bin/python -m unittest discover -s tests"""
import unittest
from unittest import mock

from appload import load_app


class Cur:
    def __init__(self, db):
        self.db = db

    def execute(self, sql, args=()):
        self.db.sql.append((sql, args))
        if "FROM users" in sql:
            self.db.rows = [{"id": 7, "username": "tester", "email": "t@example.com"}]
        elif "information_schema" in sql:
            self.db.rows = [{"IS_NULLABLE": "YES" if self.db.nullable else "NO"}]
        elif sql.startswith("SELECT id FROM products"):
            self.db.rows = [(5,)] if self.db.owns else []

    def fetchone(self):
        return self.db.rows[0] if self.db.rows else None

    def close(self):
        pass


class DB:
    def __init__(self, owns=True, nullable=True):
        self.sql, self.rows, self.owns, self.nullable, self.committed = [], [], owns, nullable, False

    def cursor(self, dictionary=False, buffered=False):
        return Cur(self)

    def commit(self):
        self.committed = True

    def close(self):
        pass


class AddToCollectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def post(self, body, db=None, logged_in=True):
        db = db or DB()
        self.app._PAID_NULLABLE = False
        client = self.app.app.test_client()
        user = self.app.User(7, "tester", "t@example.com")
        with mock.patch.object(self.app.mysql.connector, "connect", return_value=db), \
             mock.patch.object(self.app, "load_user", return_value=user):
            if logged_in:
                with client.session_transaction() as s:
                    s["_user_id"] = "7"
                    s["_fresh"] = True
            return client.post("/add-to-collection/5", json=body), db

    def insert_args(self, db):
        return [a for s, a in db.sql if s.startswith("INSERT INTO collection")]

    def test_adds_with_all_fields(self):
        r, db = self.post({"quantity": 3, "price_paid": 12.5, "priority": "high", "condition": "LIGHTLY_PLAYED"})
        self.assertEqual(r.get_json(), {"success": True})
        self.assertEqual(self.insert_args(db), [(7, 5, 3, 12.5, "high", "LIGHTLY_PLAYED")])
        self.assertTrue(db.committed)

    def test_defaults_and_unknown_values_are_cleaned(self):
        r, db = self.post({"priority": "urgent", "condition": "MINT-ish"})
        self.assertEqual(r.get_json(), {"success": True})
        self.assertEqual(self.insert_args(db), [(7, 5, 1, None, "normal", "NEAR_MINT")])   # unknown price stays unknown

    def test_unknown_price_is_zero_when_the_column_cannot_hold_null(self):
        r, db = self.post({"price_paid": None}, db=DB(nullable=False))
        self.assertEqual(self.insert_args(db)[0][3], 0)

    def test_bad_quantity_is_refused_with_a_message(self):
        for q in (0, 1000, "lots", -2):
            r, db = self.post({"quantity": q})
            self.assertEqual(r.status_code, 400, q)
            self.assertIn("Quantity", r.get_json()["error"])
            self.assertEqual(self.insert_args(db), [])

    def test_bad_price_is_refused(self):
        for p in (-1, 2_000_000):
            r, db = self.post({"price_paid": p})
            self.assertEqual(r.status_code, 400, p)
            self.assertEqual(self.insert_args(db), [])

    def test_someone_elses_or_missing_card_is_404(self):
        r, db = self.post({"quantity": 1}, db=DB(owns=False))
        self.assertEqual(r.status_code, 404)
        self.assertEqual(self.insert_args(db), [])

    def test_move_from_watchlist_clears_the_watchlist_flag(self):
        r, db = self.post({"quantity": 1, "from_watchlist": True})
        self.assertTrue(any(s.startswith("UPDATE products SET on_watchlist = 0") for s, _ in db.sql))

    def test_needs_login(self):
        r, db = self.post({"quantity": 1}, logged_in=False)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.insert_args(db), [])

    def test_database_failure_gives_a_friendly_error(self):
        client = self.app.app.test_client()
        user = self.app.User(7, "tester", "t@example.com")
        with mock.patch.object(self.app.mysql.connector, "connect", side_effect=[DB(), RuntimeError("db down")]), \
             mock.patch.object(self.app, "load_user", return_value=user):
            with client.session_transaction() as s:
                s["_user_id"] = "7"
                s["_fresh"] = True
            r = client.post("/add-to-collection/5", json={"quantity": 1})
        self.assertFalse(r.get_json()["success"])
        self.assertNotIn("db down", r.get_json()["error"])           # no internal details reach the browser


if __name__ == "__main__":
    unittest.main()
