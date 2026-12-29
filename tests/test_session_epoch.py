"""Password reset signs out other devices (session epoch). Run: venv/bin/python -m unittest discover -s tests"""
import unittest
from unittest import mock

import bcrypt
import mysql.connector

from appload import load_app
import session_epoch as se

ASH_PW = "Passw0rd!x"     # made up, for the tests


class Cur:
    def __init__(self, db):
        self.db = db

    def execute(self, sql, args=()):
        sql = " ".join(sql.split())
        self.db.sql.append((sql, args))
        if "session_epoch" in sql and not self.db.column:
            raise mysql.connector.Error("Unknown column", errno=1054)
        if sql.startswith("SELECT id, username, email, session_epoch"):
            self.db.rows = [{"id": 5, "username": "ash", "email": "a@x.com", "session_epoch": self.db.epoch}]
        elif sql.startswith("SELECT id, username, email FROM users WHERE id"):
            self.db.rows = [{"id": 5, "username": "ash", "email": "a@x.com"}]
        elif sql.startswith("SELECT id, username, email, password_hash"):
            self.db.rows = [{"id": 5, "username": "ash", "email": "a@x.com", "password_hash": self.db.pw}]
        elif sql.startswith("SELECT session_epoch"):
            self.db.rows = [{"session_epoch": self.db.epoch}]
        elif sql.startswith("UPDATE users SET session_epoch"):
            self.db.epoch += 1
        else:
            self.db.rows = []

    def fetchone(self):
        return self.db.rows[0] if self.db.rows else None

    def close(self):
        pass


class DB:
    def __init__(self, column=True, epoch=0):
        self.sql, self.rows, self.column, self.epoch = [], [], column, epoch
        self.pw = bcrypt.hashpw(ASH_PW.encode(), bcrypt.gensalt()).decode()

    def cursor(self, dictionary=False, buffered=False):
        return Cur(self)

    def commit(self): pass
    def rollback(self): pass
    def close(self): pass


class EpochTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        se._STATE.update(on=None, checked=0.0)

    def run_with(self, db, fn):
        with mock.patch.object(self.app.mysql.connector, "connect", return_value=db):
            return fn()

    def login(self, client, db):
        return self.run_with(db, lambda: client.post("/login", json={"username": "ash", "password": ASH_PW}))

    def me(self, client, db):
        return self.run_with(db, lambda: client.get("/me"))

    def test_login_then_me_works(self):
        db, c = DB(), self.app.app.test_client()
        self.assertEqual(self.login(c, db).status_code, 200)
        self.assertEqual(self.me(c, db).get_json()["user"]["username"], "ash")

    def test_bump_signs_out_old_cookie(self):
        db, c = DB(), self.app.app.test_client()
        self.login(c, db)
        db.epoch += 1                                     # a password reset happened elsewhere
        self.assertIsNone(self.me(c, db).get_json()["user"])

    def test_login_after_bump_works_again(self):
        db, c = DB(epoch=3), self.app.app.test_client()
        self.login(c, db)
        self.assertEqual(self.me(c, db).get_json()["user"]["username"], "ash")

    def test_cookie_without_number_is_current_at_zero(self):
        db, c = DB(epoch=0), self.app.app.test_client()
        with c.session_transaction() as s:                # a login made before the migration
            s["_user_id"] = "5"
            s["_fresh"] = True
        self.assertEqual(self.me(c, db).get_json()["user"]["username"], "ash")

    def test_cookie_without_number_is_out_after_bump(self):
        db, c = DB(epoch=1), self.app.app.test_client()
        with c.session_transaction() as s:
            s["_user_id"] = "5"
        self.assertIsNone(self.me(c, db).get_json()["user"])

    def test_before_migration_nothing_is_checked(self):
        db, c = DB(column=False), self.app.app.test_client()
        self.assertEqual(self.login(c, db).status_code, 200)
        self.assertEqual(self.me(c, db).get_json()["user"]["username"], "ash")

    def test_bump_without_column_is_harmless(self):
        se.bump(Cur(DB(column=False)), 5)

    def test_helpers(self):
        self.assertTrue(se.cookie_is_current(None, 0))
        self.assertTrue(se.cookie_is_current(2, 2))
        self.assertFalse(se.cookie_is_current(None, 1))
        self.assertFalse(se.cookie_is_current(1, 2))


if __name__ == "__main__":
    unittest.main()
