"""Password reset by email, with a fake database and a fake Resend. Run: venv/bin/python -m unittest discover -s tests"""
import os
import unittest
from unittest import mock

import bcrypt

from appload import load_app
import password_reset as pr

# made-up values for the tests
MAILER = "re_test_key"
SHORT_OK = "longenough1"
NEW_PW = "a-new-password"
GOOD_LINK = "goodtoken" * 5
BAD_LINK = "nope" * 10
RACE_LINK = "racetoken" * 5


class Cur:
    def __init__(self, db):
        self.db, self.rowcount = db, 1

    def execute(self, sql, args=()):
        sql = " ".join(sql.split())
        self.db.sql.append((sql, args))
        if sql.startswith("SHOW TABLES"):
            self.db.rows = [("password_resets",)] if self.db.table else []
        elif sql.startswith("SELECT id FROM users WHERE email"):
            self.db.rows = [(9,)] if args[0] in self.db.emails else []
        elif sql.startswith("SELECT id, user_id FROM password_resets"):
            self.db.rows = [(3, 9)] if self.db.valid_hash and args[0] == self.db.valid_hash else []
        elif sql.startswith("UPDATE password_resets SET used_at = NOW() WHERE id"):
            self.rowcount = 1 if self.db.claim_ok else 0
        else:
            self.db.rows = []

    def fetchone(self):
        return self.db.rows[0] if self.db.rows else None

    def close(self):
        pass


class DB:
    def __init__(self, table=True, emails=("real@example.com",), valid_hash=None, claim_ok=True):
        self.sql, self.rows, self.table, self.emails = [], [], table, set(emails)
        self.valid_hash, self.claim_ok, self.commits = valid_hash, claim_ok, 0

    def cursor(self, dictionary=False, buffered=False):
        return Cur(self)

    def commit(self):
        self.commits += 1

    def rollback(self):
        pass

    def close(self):
        pass

    def ran(self, start):
        return [a for s, a in self.sql if s.startswith(start)]


class ResetTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        self.sent = []
        patches = [
            mock.patch.dict(os.environ, {"RESEND_API_KEY": MAILER}),
            mock.patch.object(pr, "background", lambda fn, *a: fn(*a)),                      # run the email step right away
            mock.patch.object(pr, "send_email", lambda to, link, post=None: self.sent.append((to, link)) or True),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def call(self, method, path, body=None, db=None):
        db = db or DB()
        with mock.patch.object(self.app.mysql.connector, "connect", return_value=db), \
             mock.patch.object(pr.mysql.connector, "connect", return_value=db):
            client = self.app.app.test_client()
            r = client.get(path) if method == "GET" else client.post(path, json=body)
        return r, db

    # ---- off until an email key exists
    def test_status_and_forgot_are_off_without_a_key(self):
        with mock.patch.dict(os.environ, {"RESEND_API_KEY": ""}):
            self.assertEqual(self.call("GET", "/password-reset/status")[0].get_json(), {"available": False})
            r, db = self.call("POST", "/forgot-password", {"email": "real@example.com"})
            self.assertEqual(r.status_code, 503)
            self.assertIn("isn't available yet", r.get_json()["error"])
            self.assertEqual(self.sent, [])
            self.assertFalse(db.ran("INSERT INTO password_resets"))
            self.assertEqual(self.call("POST", "/reset-password", {"token": "x" * 20, "password": SHORT_OK})[0].status_code, 503)

    def test_off_until_the_table_exists(self):
        self.assertEqual(self.call("GET", "/password-reset/status", db=DB(table=False))[0].get_json(), {"available": False})
        self.assertEqual(self.call("GET", "/password-reset/status")[0].get_json(), {"available": True})
        self.assertEqual(self.call("POST", "/forgot-password", {"email": "real@example.com"}, db=DB(table=False))[0].status_code, 503)

    # ---- asking for a link
    def test_same_answer_for_known_unknown_and_junk_emails(self):
        answers = []
        for email in ("real@example.com", "nobody@example.com", "not-an-email"):
            r, _ = self.call("POST", "/forgot-password", {"email": email})
            answers.append((r.status_code, r.get_json()))
        self.assertEqual(len(set(str(a) for a in answers)), 1)                              # identical status and text
        self.assertEqual(answers[0][0], 200)
        self.assertEqual([to for to, _ in self.sent], ["real@example.com"])                # only the real account got mail

    def test_only_the_hash_is_stored_and_old_links_are_retired(self):
        r, db = self.call("POST", "/forgot-password", {"email": "Real@Example.com "})
        self.assertEqual(r.status_code, 200)
        (to, link), = self.sent
        token = link.split("token=")[1]
        self.assertTrue(link.startswith("https://buyndermarket.com/reset-password?token="))
        (args,) = db.ran("INSERT INTO password_resets")
        self.assertEqual(args[1], pr.hash_token(token))
        self.assertEqual(args[2], 45)                                                        # minutes the link lives
        self.assertEqual(len(args[1]), 64)
        self.assertNotIn(token, [str(a) for a in args])                                      # the secret itself is never stored
        self.assertTrue(db.ran("UPDATE password_resets SET used_at = NOW() WHERE user_id"))  # older links retired
        self.assertGreater(len(token), 30)

    def test_limits_per_email_and_per_ip(self):
        self.app.limiter.enabled = True
        try:
            codes = [self.call("POST", "/forgot-password", {"email": "limit1@example.com"})[0].status_code for _ in range(4)]
            self.assertEqual(codes, [200, 200, 200, 429])                                   # 3 per hour per email
            self.app.limiter.reset()
            codes = [self.call("POST", "/forgot-password", {"email": f"u{i}@example.com"})[0].status_code for i in range(6)]
            self.assertEqual(codes, [200] * 5 + [429])                                      # 5 per hour per IP
        finally:
            self.app.limiter.reset()
            self.app.limiter.enabled = False

    # ---- using the link
    def test_good_link_sets_the_password_once(self):
        db = DB(valid_hash=pr.hash_token("goodtoken" * 5))
        r, db = self.call("POST", "/reset-password", {"token": GOOD_LINK, "password": NEW_PW}, db=db)
        self.assertEqual((r.status_code, r.get_json()), (200, {"success": True}))
        (args,) = db.ran("UPDATE users SET password_hash")
        self.assertTrue(bcrypt.checkpw(b"a-new-password", args[0].encode()))
        self.assertEqual(args[1], 9)
        self.assertTrue(db.commits >= 1)
        self.assertTrue(db.ran("UPDATE password_resets SET used_at = NOW() WHERE user_id"))   # every other open link retired too
        self.assertEqual(db.ran("UPDATE users SET session_epoch"), [(9,)])                    # other devices signed out

    def test_unknown_expired_or_used_link_is_refused(self):
        r, db = self.call("POST", "/reset-password", {"token": BAD_LINK, "password": NEW_PW}, db=DB(valid_hash=None))
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, pr.BAD_LINK))
        self.assertFalse(db.ran("UPDATE users SET password_hash"))

    def test_losing_a_race_for_the_link_changes_nothing(self):
        db = DB(valid_hash=pr.hash_token("racetoken" * 5), claim_ok=False)
        r, db = self.call("POST", "/reset-password", {"token": RACE_LINK, "password": NEW_PW}, db=db)
        self.assertEqual(r.status_code, 400)
        self.assertFalse(db.ran("UPDATE users SET password_hash"))

    def test_same_password_rules_as_signup_and_a_weak_one_keeps_the_link(self):
        db = DB(valid_hash=pr.hash_token("t" * 40))
        for pw, text in (("short", "at least 8"), ("x" * 73, "too long")):
            r, db = self.call("POST", "/reset-password", {"token": "t" * 40, "password": pw}, db=db)
            self.assertEqual(r.status_code, 400)
            self.assertIn(text, r.get_json()["error"])
        self.assertFalse(db.ran("UPDATE password_resets"))                                   # the link was not used up
        self.assertFalse(db.ran("UPDATE users"))


class EmailTest(unittest.TestCase):
    def test_email_text_and_sender(self):
        with mock.patch.dict(os.environ, {"RESET_FROM_EMAIL": "", "ALERTS_FROM_EMAIL": ""}):
            msg = pr.build_email("a@example.com", "https://buyndermarket.com/reset-password?token=abc")
        self.assertEqual(msg["to"], ["a@example.com"])
        self.assertIn("token=abc", msg["text"])
        self.assertIn("expires in 45 minutes", msg["text"])
        self.assertIn("ignore this email", msg["text"])
        self.assertTrue(msg["from"].startswith("Buynder"))

    def test_send_goes_to_resend_with_the_key_and_failures_dont_raise(self):
        calls = []

        class R:
            status_code = 200

        with mock.patch.dict(os.environ, {"RESEND_API_KEY": "re_k"}):
            ok = pr.send_email("a@example.com", "https://x/y", post=lambda url, **kw: calls.append((url, kw)) or R())
            self.assertTrue(ok)
            self.assertEqual(calls[0][0], "https://api.resend.com/emails")
            self.assertEqual(calls[0][1]["headers"]["Authorization"], "Bearer re_k")

            def boom(*a, **k):
                raise pr.requests.ConnectionError("down")
            self.assertFalse(pr.send_email("a@example.com", "https://x/y", post=boom))


if __name__ == "__main__":
    unittest.main()
