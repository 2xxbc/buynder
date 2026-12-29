"""POST /bulk-update-collection with a fake database. Run: venv/bin/python -m unittest discover -s tests"""
import unittest
from unittest import mock

from appload import load_app


class Cur:
    def __init__(self, db):
        self.db, self.rowcount = db, 0

    def execute(self, sql, args=()):
        self.db.sql.append((sql, args))
        if "FROM users" in sql:
            self.db.rows = [{"id": 7, "username": "tester", "email": "t@example.com"}]
        elif "information_schema" in sql:
            self.db.rows = [{"IS_NULLABLE": "YES" if self.db.nullable else "NO"}]
        elif sql.startswith("UPDATE collection"):
            self.rowcount = self.db.matched

    def fetchone(self):
        return self.db.rows[0] if self.db.rows else (1,)

    def close(self):
        pass


class DB:
    def __init__(self, nullable=True, matched=2):
        self.sql, self.rows, self.nullable, self.matched, self.committed = [], [], nullable, matched, False

    def cursor(self, dictionary=False, buffered=False):
        return Cur(self)

    def commit(self):
        self.committed = True

    def close(self):
        pass


class BulkUpdateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def post(self, body, db=None, logged_in=True):
        db = db or DB()
        self.app._PAID_NULLABLE = False                # the app caches this answer once it is true
        client = self.app.app.test_client()
        user = self.app.User(7, "tester", "t@example.com")
        with mock.patch.object(self.app.mysql.connector, "connect", return_value=db), \
             mock.patch.object(self.app, "load_user", return_value=user):
            if logged_in:
                with client.session_transaction() as s:
                    s["_user_id"] = "7"
                    s["_fresh"] = True
            return client.post("/bulk-update-collection", json=body), db

    def update_sql(self, db):
        return [(s, a) for s, a in db.sql if s.startswith("UPDATE collection")]

    def test_needs_login(self):
        r, _ = self.post({"ids": [1], "condition": "DAMAGED"}, logged_in=False)
        self.assertEqual(r.status_code, 401)

    def test_changes_condition_only_for_my_rows(self):
        r, db = self.post({"ids": [3, 1, 3], "condition": "LIGHTLY_PLAYED"})
        self.assertEqual((r.status_code, r.get_json()), (200, {"success": True, "updated": 2}))
        (sql, args), = self.update_sql(db)
        self.assertIn("user_id = %s", sql)                       # scoped to the caller
        self.assertEqual(args, ("LIGHTLY_PLAYED", 7, 1, 3))      # ids de-duplicated and sorted
        self.assertTrue(db.committed)

    def test_price_and_condition_together(self):
        r, db = self.post({"ids": [1], "condition": "DAMAGED", "price_paid": "4.50"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.update_sql(db)[0][1], ("DAMAGED", 4.5, 7, 1))

    def test_clearing_price_paid_stores_null_after_migration_004(self):
        _, db = self.post({"ids": [1], "price_paid": None}, DB(nullable=True))
        self.assertEqual(self.update_sql(db)[0][1], (None, 7, 1))

    def test_clearing_price_paid_stores_zero_before_migration_004(self):
        _, db = self.post({"ids": [1], "price_paid": None}, DB(nullable=False))
        self.assertEqual(self.update_sql(db)[0][1], (0, 7, 1))

    def test_bad_input_changes_nothing(self):
        for body in ({}, {"ids": []}, {"ids": "1"}, {"ids": [True]}, {"ids": list(range(201)), "condition": "DAMAGED"},
                     {"ids": [1]}, {"ids": [1], "condition": "MINT"}, {"ids": [1], "price_paid": "abc"},
                     {"ids": [1], "price_paid": -3}):
            r, db = self.post(body)
            self.assertEqual(r.status_code, 400, body)
            self.assertEqual(self.update_sql(db), [], body)


if __name__ == "__main__":
    unittest.main()
