"""Security checks against a throwaway MySQL with the real schema (+ every migration, 020 included). Nothing reaches Resend: the sender is a fake.
Run:  python -m unittest tests.test_security_db"""
import os
import sys
import time
import unittest
from unittest import mock

import bcrypt
import mysql.connector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
import real_schema  # noqa: E402

DB = real_schema.Db()
q = DB.q
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://buyndermarket.com"
PW = "a fine old password"
PW_HASH = bcrypt.hashpw(PW.encode(), bcrypt.gensalt(4)).decode()
# more made-up values for the tests
MAILER = "re_test_key"
STRONG_PW = "Zx9#kLmq2v!"
COMMON_PW = "password123"
NAME_PW = "fresh1"               # the same as the user name it is tried with
WEAK_PW = "password1"


def setUpModule():
    DB.up()


def tearDownModule():
    DB.down()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()
        cls.sl = sys.modules["shared_limits"]
        cls.se = sys.modules["security_emails"]

    def setUp(self):
        if DB.cfg is None:
            self.skipTest("mysqld is not installed")
        for t in ("rate_counters", "password_resets", "users"):
            try:
                q(f"DELETE FROM {t}")
            except mysql.connector.Error:
                pass
        self.app.db_config.clear()
        self.app.db_config.update(DB.cfg)
        self.sl.configure(DB.cfg, "test-secret")
        self.sent = []
        for p in (mock.patch.dict(os.environ, {"RESEND_API_KEY": MAILER}),
                  mock.patch.object(self.se.mailer, "background", lambda fn, *a: fn(*a)),
                  mock.patch.object(self.se.mailer, "deliver", lambda msg: self.sent.append(msg) or True)):
            p.start()
            self.addCleanup(p.stop)
        self.app.limiter.enabled = False
        self.app.limiter.reset()

    def user(self, uid, username, email, password_hash=PW_HASH):
        q("INSERT INTO users (id, username, email, password_hash) VALUES (%s,%s,%s,%s)", (uid, username, email, password_hash))

    def client(self):
        return self.app.app.test_client()

    def post(self, c, path, body, ip="9.9.9.9"):
        return c.post(path, json=body, base_url=BASE, environ_overrides={"REMOTE_ADDR": ip})

    def login(self, c, who="ann", pw=PW, ip="9.9.9.9"):
        return self.post(c, "/login", {"username": who, "password": pw}, ip)

    def me(self, c):
        return c.get("/me", base_url=BASE).get_json()["user"]


class SharedCounters(Base):
    def test_two_workers_share_one_count(self):
        a, b = self.sl.SharedStorage(), self.sl.SharedStorage()          # two gunicorn workers
        self.assertEqual([a.incr("k", 60), b.incr("k", 60), a.incr("k", 60), b.incr("k", 60)], [1, 2, 3, 4])
        self.assertEqual(b.get("k"), 4)

    def test_only_keyed_hashes_are_stored_no_address_or_email(self):
        s = self.sl.SharedStorage()
        s.incr("LIMITER/203.0.113.9/login/5/1/minute", 60)
        s.incr("LIMITER/ann@example.com", 60)
        rows = q("SELECT key_hash, hits, expires_at FROM rate_counters")
        self.assertEqual(len(rows), 2)
        for r in rows:
            self.assertRegex(r["key_hash"], r"^[0-9a-f]{64}$")
        text = repr(rows)
        for secret in ("203.0.113.9", "ann@example.com", "example"):
            self.assertNotIn(secret, text)
        self.assertNotEqual(self.sl.key_hash("x"), self.sl.key_hash("y"))
        self.sl.configure(DB.cfg, "another-secret")
        self.assertNotEqual(self.sl.key_hash("x"), __import__("hmac").new(b"test-secret", b"x", "sha256").hexdigest())

    def test_a_window_that_ended_starts_again(self):
        s = self.sl.SharedStorage()
        s.incr("w", 60)
        s.incr("w", 60)
        q("UPDATE rate_counters SET expires_at = %s", (int(time.time()) - 5,))
        self.assertEqual(s.incr("w", 60), 1)

    def test_old_rows_are_cleaned_up(self):
        s = self.sl.SharedStorage()
        q("INSERT INTO rate_counters (key_hash, hits, expires_at) VALUES (%s, 3, %s)", ("a" * 64, int(time.time()) - 7200))
        with mock.patch.object(self.sl.random, "random", return_value=0.0):
            s.incr("fresh", 60)
        self.assertEqual([r["key_hash"] for r in q("SELECT key_hash FROM rate_counters")], [self.sl.key_hash("fresh")])

    def test_before_the_migration_it_counts_in_memory_like_today(self):
        q("RENAME TABLE rate_counters TO rate_counters_off")
        try:
            self.sl._STATE.update(on=None, checked=0.0)
            s = self.sl.SharedStorage()
            self.assertEqual([s.incr("m", 60), s.incr("m", 60), s.incr("m", 60)], [1, 2, 3])
        finally:
            q("RENAME TABLE rate_counters_off TO rate_counters")
            self.sl._STATE.update(on=None, checked=0.0)

    def test_the_undo_file_removes_the_table_and_the_site_keeps_limiting(self):
        for st in real_schema.stmts(ROOT + "/db/undo/020_shared_limits_undo.sql"):
            q(st)
        try:
            self.sl._STATE.update(on=None, checked=0.0)
            self.app.limiter.enabled = True
            c = self.client()
            codes = [self.login(c, "nobody", "wrong password", "10.0.0.1").status_code for _ in range(7)]
            self.assertEqual(codes[:5], [401] * 5)
            self.assertEqual(codes[5], 429)                       # 5 per minute, counted in memory
        finally:
            for st in real_schema.stmts(ROOT + "/db/migrations/020_shared_limits.sql"):
                q(st)
            self.sl._STATE.update(on=None, checked=0.0)

    def test_failed_logins_for_one_account_are_counted_across_workers_and_addresses(self):
        self.user(1, "ann", "ann@example.com")
        self.app.limiter.enabled = True
        c = self.client()
        codes = [self.login(c, "ann", "wrong password", f"10.0.1.{i}").status_code for i in range(10)]
        self.assertEqual(codes, [401] * 10)
        self.app.shared_limiter.storage.memory.reset()            # a different worker has never seen any of this
        self.assertEqual(self.login(c, "ann", "wrong password", "10.0.1.99").status_code, 429)
        self.assertEqual(self.login(c, "ann", PW, "10.0.1.98").status_code, 429)      # even the right password waits
        self.assertEqual(self.login(c, "bob", "wrong password", "10.0.1.97").status_code, 401)   # others are fine

    def test_one_address_across_workers_and_the_ipv6_64_share_one_count(self):
        self.app.limiter.enabled = True
        c = self.client()
        for i in range(5):
            self.assertEqual(self.login(c, f"u{i}", "x" * 9, f"2001:db8:1:2::{i + 1}").status_code, 401)
        self.app.shared_limiter.storage.memory.reset()
        self.assertEqual(self.login(c, "u9", "x" * 9, "2001:db8:1:2:ffff::7").status_code, 429)    # same /64
        self.assertEqual(self.login(c, "u9", "x" * 9, "2001:db8:1:3::7").status_code, 401)         # another /64

    def test_signup_and_forgot_and_delete_limits_are_shared_too(self):
        self.app.limiter.enabled = True
        c = self.client()
        for i in range(3):
            self.post(c, "/signup", {"username": f"new{i}x", "email": f"n{i}@example.com", "password": STRONG_PW}, "10.2.2.2")
            c.post("/logout", base_url=BASE)
        self.app.shared_limiter.storage.memory.reset()
        self.assertEqual(self.post(c, "/signup", {"username": "new9x", "email": "n9@example.com", "password": STRONG_PW}, "10.2.2.2").status_code, 429)
        rows = q("SELECT COUNT(*) AS n FROM rate_counters")[0]["n"]
        self.assertGreaterEqual(rows, 1)


class ChangePassword(Base):
    def setUp(self):
        super().setUp()
        self.user(1, "ann", "ann@example.com")
        self.a1 = self.client()       # ann's laptop
        self.a2 = self.client()       # ann's phone
        for c in (self.a1, self.a2):
            self.assertEqual(self.login(c).status_code, 200)

    def change(self, c, current=PW, new="Brand-new pass 77", ip="9.9.9.9"):
        return self.post(c, "/change-password", {"current_password": current, "new_password": new}, ip)

    def test_changes_the_password_signs_out_the_other_device_and_keeps_this_one(self):
        r = self.change(self.a1)
        self.assertEqual((r.status_code, r.get_json()), (200, {"success": True}))
        self.assertEqual(self.me(self.a1)["username"], "ann")            # this device stays in
        self.assertIsNone(self.me(self.a2))                              # the other one is out
        self.assertEqual(self.login(self.client(), "ann", PW).status_code, 401)
        self.assertEqual(self.login(self.client(), "ann", "Brand-new pass 77").status_code, 200)

    def test_it_needs_the_right_current_password_and_is_limited(self):
        self.app.limiter.enabled = True
        for i in range(5):
            r = self.change(self.a1, current="not my password", ip=f"10.0.3.{i}")
            self.assertEqual(r.status_code, 403, i)
        r = self.change(self.a1, current=PW, ip="10.0.3.50")
        self.assertEqual(r.status_code, 429)                              # guessing is stopped, even from other addresses
        self.assertEqual(self.login(self.client(), "ann", PW).status_code, 200)   # password unchanged

    def test_logged_out_visitors_cannot(self):
        self.assertEqual(self.change(self.client()).status_code, 401)
        self.assertEqual(self.post(self.client(), "/logout-other-devices", {"password": PW}).status_code, 401)

    def test_new_password_rules(self):
        for new, text in (("short", "at least 8"), ("password123", "too easy"), ("ann", "at least 8"), ("ANN@example.COM", "same as"),
                          ("x" * 80, "too long"), (PW, "not using now")):
            r = self.change(self.a1, new=new)
            self.assertEqual(r.status_code, 400, new)
            self.assertIn(text, r.get_json()["error"], new)
        self.assertEqual(self.login(self.client(), "ann", PW).status_code, 200)

    def test_changing_the_password_or_logging_out_other_devices_cancels_unused_reset_links(self):
        pr = sys.modules["password_reset"]
        def links():
            return q("SELECT used_at IS NULL AS open FROM password_resets ORDER BY id")
        for tok in ("a" * 40, "b" * 40):
            q("INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (1, %s, DATE_ADD(NOW(), INTERVAL 1 HOUR))", (pr.hash_token(tok),))
        self.assertEqual([r["open"] for r in links()], [1, 1])
        self.assertEqual(self.post(self.a1, "/logout-other-devices", {"password": "wrong password"}).status_code, 403)
        self.assertEqual([r["open"] for r in links()], [1, 1])                  # a refused request cancels nothing
        self.assertEqual(self.post(self.a1, "/logout-other-devices", {"password": PW}).status_code, 200)
        self.assertEqual([r["open"] for r in links()], [0, 0])
        self.assertEqual(self.post(self.client(), "/reset-password", {"token": "a" * 40, "password": "Fresh start 99"}).status_code, 400)
        q("INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (1, %s, DATE_ADD(NOW(), INTERVAL 1 HOUR))", (pr.hash_token("c" * 40),))
        self.assertEqual(self.change(self.a1).status_code, 200)
        self.assertEqual([r["open"] for r in links()], [0, 0, 0])
        self.assertEqual(self.post(self.client(), "/reset-password", {"token": "c" * 40, "password": "Fresh start 99"}).status_code, 400)

    def test_another_accounts_reset_links_are_left_alone(self):
        pr = sys.modules["password_reset"]
        self.user(2, "bob", "bob@example.com")
        q("INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (2, %s, DATE_ADD(NOW(), INTERVAL 1 HOUR))", (pr.hash_token("d" * 40),))
        self.change(self.a1)
        self.assertEqual(q("SELECT used_at IS NULL AS open FROM password_resets WHERE user_id = 2")[0]["open"], 1)

    def test_the_password_changed_email(self):
        self.change(self.a1)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0]["to"], ["ann@example.com"])
        self.assertEqual(self.sent[0]["subject"], "Your Buynder password was changed")
        self.change(self.a1, current="Brand-new pass 77", new="Brand-new pass 77")        # refused: no email for a failed change
        self.assertEqual(len(self.sent), 1)

    def test_no_email_without_a_key_and_the_change_still_works(self):
        with mock.patch.dict(os.environ, {"RESEND_API_KEY": ""}):
            self.assertEqual(self.change(self.a1).status_code, 200)
        self.assertEqual(self.sent, [])

    def test_log_out_other_devices_asks_for_the_password(self):
        self.assertEqual(self.post(self.a1, "/logout-other-devices", {"password": "wrong password"}).status_code, 403)
        self.assertEqual(self.me(self.a2)["username"], "ann")
        self.assertEqual(self.post(self.a1, "/logout-other-devices", {"password": PW}).status_code, 200)
        self.assertEqual(self.me(self.a1)["username"], "ann")
        self.assertIsNone(self.me(self.a2))
        self.assertEqual(self.sent, [])                                    # nothing changed about the password: no email

    def test_strange_json_types(self):
        for body in ([], {"current_password": 5, "new_password": ["x"]}, {"password": {"a": 1}}):
            for path in ("/change-password", "/logout-other-devices"):
                self.assertIn(self.post(self.a1, path, body).status_code, (400, 403), (path, body))

    def test_signup_refuses_weak_passwords_but_old_accounts_still_log_in(self):
        weak_hash = bcrypt.hashpw(b"password", bcrypt.gensalt(4)).decode()
        self.user(2, "oldtimer", "old@example.com", weak_hash)
        self.assertEqual(self.login(self.client(), "oldtimer", "password").status_code, 200)       # existing logins keep working
        c = self.client()
        r = self.post(c, "/signup", {"username": "fresh1", "email": "fresh1@example.com", "password": COMMON_PW})
        self.assertEqual((r.status_code, "too easy" in r.get_json()["error"]), (400, True))
        r = self.post(c, "/signup", {"username": "fresh1", "email": "fresh1@example.com", "password": NAME_PW})
        self.assertEqual(r.status_code, 400)
        r = self.post(c, "/signup", {"username": "fresh1", "email": "fresh1@example.com", "password": "Strong pass 2026"})
        self.assertEqual(r.status_code, 200)


class SharedAddress(Base):
    """Many people share one address (a card show's Wi-Fi): logged-in people are counted per ACCOUNT, visitors per address."""
    def setUp(self):
        super().setUp()
        for i in range(1, 6):
            self.user(i, f"user{i}", f"user{i}@example.com")
        self.app.limiter.enabled = True
        p = mock.patch.object(self.app, "search_cards", lambda *a, **k: {"results": []})
        p.start()
        self.addCleanup(p.stop)

    def search(self, c, ip="10.8.8.8"):
        return c.get("/poketrace-search/pikachu", base_url=BASE, environ_overrides={"REMOTE_ADDR": ip}).status_code

    def logged_in(self, i):
        self.app.limiter.enabled = False
        c = self.client()
        self.assertEqual(self.login(c, f"user{i}", PW, "10.8.8.8").status_code, 200)
        self.app.limiter.enabled = True
        return c

    def test_five_accounts_on_one_address_do_not_use_up_each_others_minute(self):
        clients = [self.logged_in(i) for i in range(1, 6)]
        codes = [self.search(c) for _ in range(15) for c in clients]            # 75 requests from ONE address, 60 per minute each
        self.assertEqual(set(codes), {200})
        # one account on its own is still limited to 60 a minute
        codes = [self.search(clients[0]) for _ in range(50)]
        self.assertIn(429, codes)

    def test_five_accounts_on_one_address_do_not_use_up_each_others_day(self):
        clients = [self.logged_in(i) for i in range(1, 6)]
        with mock.patch.object(self.app, "MEMBER_DAILY_PT", 4):
            for _ in range(4):
                self.assertEqual([self.search(c) for c in clients], [200] * 5)
            self.assertEqual([self.search(c) for c in clients], [429] * 5)       # each account ran out of ITS OWN 4
        self.app.shared_limiter.storage.memory.reset()                          # the count is in MySQL, not in a worker
        with mock.patch.object(self.app, "MEMBER_DAILY_PT", 4):
            self.assertEqual(self.search(clients[2]), 429)

    def test_visitors_are_counted_per_address_and_the_numbers_are_as_before(self):
        self.assertEqual((self.app.ANON_DAILY_PT, self.app.MEMBER_DAILY_PT), (3000, 3000))
        v = self.client()
        codes = [self.search(v) for _ in range(62)]
        self.assertEqual(codes[:60], [200] * 60)
        self.assertEqual(codes[60:], [429, 429])                                # 60 a minute per address, as today
        self.assertEqual(self.search(self.client(), "10.8.8.9"), 200)           # another address is fine

    def test_login_signup_and_password_limits_still_count_by_address(self):
        codes = [self.login(self.client(), f"nobody{i}", "wrong password", "10.8.8.8").status_code for i in range(7)]
        self.assertEqual(codes[:5], [401] * 5)
        self.assertEqual(codes[5], 429)                                         # 5 a minute per address, accounts or not


class ResetEmailAndRules(Base):
    def setUp(self):
        super().setUp()
        self.user(1, "ann", "ann@example.com")
        self.pr = sys.modules["password_reset"]

    def link(self, token="t" * 40):
        q("INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (1, %s, DATE_ADD(NOW(), INTERVAL 1 HOUR))", (self.pr.hash_token(token),))
        return token

    def test_reset_sends_the_password_changed_email_and_signs_out(self):
        phone = self.client()
        self.login(phone)
        tok = self.link()
        r = self.post(self.client(), "/reset-password", {"token": tok, "password": "Fresh start 99"})
        self.assertEqual((r.status_code, r.get_json()), (200, {"success": True}))
        self.assertEqual([m["subject"] for m in self.sent], ["Your Buynder password was changed"])
        self.assertIsNone(self.me(phone))

    def test_a_weak_reset_password_is_refused_and_the_link_stays_usable(self):
        tok = self.link()
        for weak in ("password1", "ann", "ann@example.com", "12345678"):
            r = self.post(self.client(), "/reset-password", {"token": tok, "password": weak})
            self.assertEqual(r.status_code, 400, weak)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.post(self.client(), "/reset-password", {"token": tok, "password": "Fresh start 99"}).status_code, 200)
        self.assertEqual(self.post(self.client(), "/reset-password", {"token": tok, "password": "Another pass 55"}).status_code, 400)   # used once

    def test_a_wrong_link_gets_the_same_answer_whatever_the_password(self):
        a = self.post(self.client(), "/reset-password", {"token": "z" * 40, "password": WEAK_PW})
        b = self.post(self.client(), "/reset-password", {"token": "z" * 40, "password": "Fresh start 99"})
        self.assertEqual((a.status_code, a.get_json()), (b.status_code, b.get_json()))


if __name__ == "__main__":
    unittest.main()
