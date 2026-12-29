"""Log in with username OR email, the welcome email with its confirm link, and the "new login" email for new devices (feature/login-emails).
Real throwaway MySQL (real schema), a FAKE sender (nothing ever reaches Resend), no real accounts.
Class 1 runs with migration 018, class 2 first undoes it (db/undo/018_login_emails_undo.sql) to prove the site works as before.
Run:  python -m unittest tests.test_login_emails"""
import hashlib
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
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = "https://buyndermarket.com"
PW = "secret-pass-1"
MAILER = "re_test_key"                                    # made up, for the tests
PW_HASH = bcrypt.hashpw(PW.encode(), bcrypt.gensalt(4)).decode()      # cheap rounds: only the tests use these
TABLES = ("email_confirmations", "known_devices", "account_mail_log")


def setUpModule():
    DB.up()


def tearDownModule():
    DB.down()


def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Base(unittest.TestCase):
    with018 = True

    @classmethod
    def setUpClass(cls):
        cls.app = load_app()
        cls.le = sys.modules["login_emails"]

    def setUp(self):
        if DB.cfg is None:
            self.skipTest("mysqld is not installed")
        for t in (TABLES if self.with018 else ()) + ("password_resets", "users"):
            q(f"DELETE FROM {t}")
        self.app.db_config.clear()
        self.app.db_config.update(DB.cfg)
        self.le._STATE.update(yes=False, checked=0.0)
        self.sent = []
        for p in (mock.patch.dict(os.environ, {"RESEND_API_KEY": MAILER}),
                  mock.patch.object(self.le.mailer, "background", lambda fn, *a: fn(*a)),          # the email step runs right away
                  mock.patch.object(self.le, "deliver", lambda msg: self.sent.append(msg) or True)):
            p.start()
            self.addCleanup(p.stop)
        self.app.limiter.enabled = False
        self.app.limiter.reset()

    # ---- helpers
    def user(self, uid, username, email, confirmed=False, password_hash=PW_HASH):
        q("INSERT INTO users (id, username, email, password_hash) VALUES (%s,%s,%s,%s)", (uid, username, email, password_hash))
        if confirmed and self.with018:
            q("UPDATE users SET email_confirmed_at = NOW() WHERE id = %s", (uid,))

    def post(self, client, path, body, ip="9.9.9.9"):
        return client.post(path, json=body, base_url=BASE, environ_overrides={"REMOTE_ADDR": ip})

    def get(self, client, path, ip="9.9.9.9"):
        return client.get(path, base_url=BASE, environ_overrides={"REMOTE_ADDR": ip})

    def login(self, client, who, password=PW, ip="9.9.9.9"):
        return self.post(client, "/login", {"username": who, "password": password}, ip)

    def client(self):
        return self.app.app.test_client()         # its own cookie jar = its own browser

    def tokens(self):
        return [re.search(r"token=([\w-]+)", m["text"]).group(1) for m in self.sent if "confirm-email?token=" in m["text"]]


class Test1With018(Base):
    # ---------------------------------------------------------------- 1. log in by username or email
    def test_login_by_username_and_by_email_ignoring_case_and_outside_spaces(self):
        self.user(1, "ann", "ann@example.com")
        for who in ("ann", "  ann ", "ann@example.com", "  Ann@Example.COM  "):
            r = self.login(self.client(), who)
            self.assertEqual(r.status_code, 200, who)
            self.assertEqual(r.get_json()["user"]["id"], 1)

    def test_a_username_that_equals_someone_elses_email_wins_over_the_email(self):
        self.user(1, "bob@example.com", "bob-real@example.com")            # an older account whose USERNAME looks like an email
        self.user(2, "carol", "bob@example.com")                            # ...and another person whose EMAIL is that text
        r = self.login(self.client(), "bob@example.com")
        self.assertEqual(r.get_json()["user"]["id"], 1)                     # the exact username match wins
        self.assertEqual(self.login(self.client(), "bob-real@example.com").get_json()["user"]["id"], 1)
        self.assertEqual(self.login(self.client(), "carol").get_json()["user"]["id"], 2)

    def test_new_signups_may_not_use_an_at_sign_in_the_username_but_old_ones_keep_working(self):
        r = self.post(self.client(), "/signup", {"username": "me@home", "email": "me@example.com", "password": PW})
        self.assertEqual(r.status_code, 400)
        self.assertIn("can't contain @", r.get_json()["error"])
        self.assertEqual(q("SELECT COUNT(*) AS n FROM users")[0]["n"], 0)
        self.user(1, "old@name", "old@example.com")
        self.assertEqual(self.login(self.client(), "old@name").status_code, 200)

    def test_wrong_name_wrong_email_and_wrong_password_look_exactly_the_same(self):
        self.user(1, "ann", "ann@example.com")
        answers = [self.login(self.client(), who, pw) for who, pw in (("ann", "nope-nope-1"), ("ann@example.com", "nope-nope-1"),
                                                                     ("ghost", PW), ("ghost@example.com", PW), ("ghost", "nope-nope-1"))]
        self.assertEqual({r.status_code for r in answers}, {401})
        self.assertEqual({r.get_data() for r in answers}, {answers[0].get_data()})
        self.assertEqual(answers[0].get_json(), {"error": "Invalid username or password"})

    def test_one_bcrypt_check_in_every_case(self):
        self.user(1, "ann", "ann@example.com")
        for who, pw in (("ann", PW), ("ann@example.com", PW), ("ann", "wrong-wrong-1"), ("ghost", PW), ("ghost@example.com", "x" * 10)):
            with mock.patch.object(self.app.bcrypt, "checkpw", wraps=bcrypt.checkpw) as spy:
                self.login(self.client(), who, pw)
            self.assertEqual(spy.call_count, 1, (who, pw))

    def test_the_failed_login_limit_is_per_account_not_per_way_of_naming_it(self):
        self.user(1, "ann", "ann@example.com")
        self.user(2, "bob", "bob@example.com")
        self.app.limiter.enabled = True
        self.app.limiter.reset()
        c = self.client()
        codes = []
        for i in range(10):                                                  # 5 tries by username + 5 by email = 10 failures on ONE account
            codes.append(self.login(c, "ann" if i % 2 == 0 else "Ann@example.com", "wrong-wrong-1", ip=f"10.0.0.{i + 1}").status_code)
        self.assertEqual(codes, [401] * 10)
        self.assertEqual(self.login(c, "ann", PW, ip="10.0.1.1").status_code, 429)                  # even the right password: the account is locked for now
        self.assertEqual(self.login(c, "ann@example.com", PW, ip="10.0.1.2").status_code, 429)      # and so is the other way of naming it
        self.assertEqual(self.login(c, "bob", PW, ip="10.0.1.3").status_code, 200)                  # other accounts are not affected

    def test_unknown_names_keep_their_own_limit_key(self):
        self.user(1, "ann", "ann@example.com")
        self.app.limiter.enabled = True
        self.app.limiter.reset()
        c = self.client()
        for i in range(10):
            self.assertEqual(self.login(c, "ghost" if i % 2 else "GHOST", PW, ip=f"10.0.0.{i + 1}").status_code, 401)
        self.assertEqual(self.login(c, "ghost", PW, ip="10.0.1.1").status_code, 429)
        self.assertEqual(self.login(c, "ann", PW, ip="10.0.1.2").status_code, 200)                  # a real account has a different key

    def test_two_accounts_cannot_share_an_email_in_different_case(self):
        """What I found: users.email is utf8mb4_0900_ai_ci (case AND accent insensitive) with a UNIQUE key, so the database refuses the second one."""
        self.user(1, "ann", "ann@example.com")
        with self.assertRaises(mysql.connector.IntegrityError):
            self.user(2, "ann2", "ANN@Example.com")
        with self.assertRaises(mysql.connector.IntegrityError):
            self.user(3, "ann3", "ann@example.com")
        col = q("SELECT COLLATION_NAME AS c FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'users' AND column_name = 'email'")[0]["c"]
        self.assertEqual(col, "utf8mb4_0900_ai_ci")
        idx = q("SELECT NON_UNIQUE AS n FROM information_schema.statistics WHERE table_schema = DATABASE() AND table_name = 'users' AND index_name = 'email'")
        self.assertEqual([r["n"] for r in idx], [0])

    def test_an_accent_only_difference_in_the_email_is_not_a_match(self):
        self.user(1, "jose", "jose@example.com")
        self.assertEqual(self.login(self.client(), "josé@example.com").status_code, 401)           # the database would match it; the code re-checks letter for letter

    # ---------------------------------------------------------------- 2. welcome email with a confirm link
    def signup(self, client=None, name="newbie", email="Newbie@Example.com"):
        return self.post(client or self.client(), "/signup", {"username": name, "email": email, "password": PW})

    def test_signup_sends_the_welcome_email_with_a_hashed_three_day_link(self):
        r = self.signup()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.sent), 1)
        mail = self.sent[0]
        self.assertEqual(mail["to"], ["newbie@example.com"])
        for word in ("newbie", "Newbie"):                                    # nothing a stranger can choose goes into the email
            self.assertNotIn(word, mail["text"] + mail["html"] + mail["subject"])
        self.assertEqual(mail["subject"], "Your Buynder account has been made")
        self.assertTrue(mail["text"].startswith("Your Buynder account has been made with this email address."))
        for must in ("confirm that this email is yours", "Confirm button", "ignore this email"):
            self.assertIn(must, mail["text"])
        self.assertIn("Your Buynder account has been made with this email address.", mail["html"])
        (token,) = self.tokens()
        self.assertIn(f"{self.le.SITE}/confirm-email?token={token}", mail["text"])
        rows = q("SELECT token_hash, used_at, expires_at > NOW() + INTERVAL 71 HOUR AS long_enough, expires_at < NOW() + INTERVAL 73 HOUR AS short_enough FROM email_confirmations")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["token_hash"], sha(token))                   # only the hash is stored
        self.assertNotIn(token, str(q("SELECT * FROM email_confirmations")))
        self.assertTrue(rows[0]["long_enough"] and rows[0]["short_enough"] and rows[0]["used_at"] is None)   # 3 days
        self.assertIsNone(q("SELECT email_confirmed_at AS c FROM users")[0]["c"])

    def test_a_get_never_confirms_only_the_button_does(self):
        self.signup()
        (token,) = self.tokens()
        c = self.client()
        for _ in range(2):
            self.assertEqual(self.get(c, f"/confirm-email/status?token={token}").get_json(), {"state": "ok"})
        self.assertEqual(self.get(c, f"/confirm-email?token={token}").status_code, 405)    # the API route only takes the button's POST; the emailed address itself is a page of the site
        self.assertIsNone(q("SELECT email_confirmed_at AS c FROM users")[0]["c"])
        self.assertIsNone(q("SELECT used_at FROM email_confirmations")[0]["used_at"])
        r = self.post(c, "/confirm-email", {"token": token})
        self.assertEqual((r.status_code, r.get_json()), (200, {"success": True}))
        self.assertIsNotNone(q("SELECT email_confirmed_at AS c FROM users")[0]["c"])
        self.assertIsNotNone(q("SELECT used_at FROM email_confirmations")[0]["used_at"])

    def test_a_used_link_an_expired_link_and_a_wrong_link(self):
        self.signup()
        (token,) = self.tokens()
        c = self.client()
        self.assertEqual(self.post(c, "/confirm-email", {"token": token}).status_code, 200)
        r = self.post(c, "/confirm-email", {"token": token})                  # used
        self.assertEqual((r.status_code, r.get_json()["state"]), (400, "used"))
        self.assertEqual(self.get(c, f"/confirm-email/status?token={token}").get_json(), {"state": "used"})
        q("UPDATE users SET email_confirmed_at = NULL")
        q("UPDATE email_confirmations SET used_at = NULL, expires_at = NOW() - INTERVAL 1 MINUTE")
        r = self.post(c, "/confirm-email", {"token": token})                  # expired
        self.assertEqual((r.status_code, r.get_json()["state"]), (400, "expired"))
        self.assertEqual(self.get(c, f"/confirm-email/status?token={token}").get_json(), {"state": "expired"})
        self.assertIsNone(q("SELECT email_confirmed_at AS c FROM users")[0]["c"])
        for bad in ("x" * 30, "short", "", "../../etc/passwd" + "a" * 20):
            r = self.post(c, "/confirm-email", {"token": bad})
            self.assertEqual((r.status_code, r.get_json()["state"]), (400, "unknown"))
            self.assertEqual(self.get(c, "/confirm-email/status?token=" + bad).get_json(), {"state": "unknown"})
        self.assertIsNone(q("SELECT email_confirmed_at AS c FROM users")[0]["c"])

    def test_signup_never_waits_or_fails_because_of_email(self):
        with mock.patch.object(self.le, "deliver", side_effect=RuntimeError("Resend is down")):
            r = self.signup()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM users")[0]["n"], 1)
        with mock.patch.object(self.le.mailer, "background", side_effect=RuntimeError("no threads")):
            r = self.signup(name="second", email="second@example.com")
        self.assertEqual(r.status_code, 200)

    def test_failures_are_logged_without_the_address_or_the_link(self):
        with mock.patch.object(self.le, "deliver", return_value=False), self.assertLogs(self.app.app.logger, level="WARNING") as logs:
            self.signup(name="loggy", email="loggy@example.com")
        text = "\n".join(logs.output)
        self.assertIn("not accepted", text)
        for secret in ("loggy@example.com", "confirm-email?token", "loggy"):
            self.assertNotIn(secret, text)

    def test_no_key_means_nothing_is_sent_and_signup_works_as_before(self):
        with mock.patch.dict(os.environ, {"RESEND_API_KEY": ""}):
            r = self.signup()
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.sent, [])
            self.assertEqual(q("SELECT COUNT(*) AS n FROM email_confirmations")[0]["n"], 0)
            me = self.get(self.client(), "/me")
            self.assertIsNone(me.get_json()["user"])
            c = self.client()
            self.login(c, "newbie")
            flags = self.get(c, "/me").get_json()["user"]
            self.assertEqual((flags["email_confirmed"], flags["email_sending"]), (False, False))   # Settings shows nothing and offers no "send again"
            r = self.post(c, "/resend-confirmation", {})
            self.assertEqual(r.status_code, 503)
            self.assertEqual(self.sent, [])

    def test_resend_is_limited_to_three_an_hour_per_account_and_skips_confirmed(self):
        self.user(1, "ann", "ann@example.com")
        self.user(2, "bob", "bob@example.com")
        c = self.client()
        self.login(c, "ann")
        flags = self.get(c, "/me").get_json()["user"]
        self.assertEqual((flags["email_confirmed"], flags["email_sending"]), (False, True))
        codes = [self.post(c, "/resend-confirmation", {}, ip=f"10.1.1.{i}").status_code for i in range(5)]
        self.assertEqual(codes, [200, 200, 200, 429, 429])
        self.assertEqual(len(self.tokens()), 3)
        for m in self.sent:                                                    # asked for from Settings: its own subject and first line
            self.assertEqual(m["subject"], "Confirm your email for Buynder")
            self.assertTrue(m["text"].startswith("Someone asked to confirm this email address for a Buynder account."))
            self.assertNotIn("has been made", m["text"] + m["subject"])
        self.assertEqual(self.post(c, "/resend-confirmation", {}, ip="10.1.1.9").get_json().get("error"), self.le.TOO_MANY)
        live = q("SELECT COUNT(*) AS n FROM email_confirmations WHERE user_id = 1 AND used_at IS NULL")[0]["n"]
        self.assertEqual(live, 1)                                              # asking again retires the older links
        c2 = self.client()
        self.login(c2, "bob")
        self.assertEqual(self.post(c2, "/resend-confirmation", {}).status_code, 200)           # bob has his own allowance
        q("UPDATE users SET email_confirmed_at = NOW() WHERE id = 2")
        before = len(self.sent)
        r = self.post(c2, "/resend-confirmation", {})
        self.assertEqual((r.status_code, r.get_json().get("confirmed")), (200, True))
        self.assertEqual(len(self.sent), before)                               # already confirmed: no email
        self.assertEqual(self.post(self.client(), "/resend-confirmation", {}).status_code, 401)   # not logged in

    def test_nothing_in_the_code_changes_an_email_address_so_there_is_no_state_to_clear(self):
        """The task says: if an email can be changed anywhere, that clears the confirmed state. Today it cannot (no route does it);
        login_emails.clear_confirmed() is ready, and this test fails the day somebody adds such a route without calling it."""
        offenders = []
        for name in os.listdir(ROOT):
            if name.endswith(".py") and name not in ("login_emails.py",):
                with open(os.path.join(ROOT, name)) as f:
                    src = f.read()
                if re.search(r"UPDATE\s+users\s+SET[^\"']*\bemail\s*=", src, re.I):
                    offenders.append(name)
        self.assertEqual(offenders, [])
        self.user(1, "ann", "ann@example.com", confirmed=True)
        q("INSERT INTO email_confirmations (user_id, token_hash, expires_at) VALUES (1, %s, NOW() + INTERVAL 1 DAY)", (sha("t" * 30),))
        conn = mysql.connector.connect(**DB.cfg)
        cur = conn.cursor()
        self.le.clear_confirmed(cur, 1)
        conn.commit()
        conn.close()
        self.assertIsNone(q("SELECT email_confirmed_at AS c FROM users")[0]["c"])
        self.assertIsNotNone(q("SELECT used_at FROM email_confirmations")[0]["used_at"])

    # ---------------------------------------------------------------- 3. "new login" email, new devices only
    def device_rows(self, uid=None):
        return q("SELECT * FROM known_devices" + (f" WHERE user_id = {uid}" if uid else ""))

    def newdevice_mails(self):
        return [m for m in self.sent if "New login" in m["subject"]]

    def test_the_device_used_to_sign_up_is_known_so_logging_in_again_there_sends_nothing(self):
        c = self.client()
        self.signup(c)
        self.assertEqual(len(self.device_rows()), 1)
        q("UPDATE users SET email_confirmed_at = NOW()")
        self.login(c, "newbie")
        self.login(c, "newbie@example.com")
        self.assertEqual(self.newdevice_mails(), [])
        self.assertEqual(len(self.device_rows()), 1)
        row = self.device_rows()[0]
        self.assertEqual(len(row["device_hash"]), 64)

    def test_a_new_device_of_a_confirmed_address_gets_one_email_with_the_time_in_utc_and_no_ip_or_place(self):
        c1 = self.client()
        self.signup(c1)
        q("UPDATE users SET email_confirmed_at = NOW()")
        c2 = self.client()
        r = self.login(c2, "newbie", ip="203.0.113.77")
        self.assertEqual(r.status_code, 200)
        mails = self.newdevice_mails()
        self.assertEqual(len(mails), 1)
        self.assertEqual(mails[0]["to"], ["newbie@example.com"])
        body = mails[0]["text"] + mails[0]["html"]
        self.assertRegex(body, r"\d{4}-\d\d-\d\d \d\d:\d\d UTC")
        self.assertIn("change your password", body)
        self.assertNotIn("203.0.113.77", body)
        self.assertNotIn("newbie", body.replace("newbie@example.com", ""))
        self.login(c2, "newbie")                                              # the same device again: known now
        self.assertEqual(len(self.newdevice_mails()), 1)
        cols = {r["Field"] for r in q("SHOW COLUMNS FROM known_devices")}
        self.assertEqual(cols, {"id", "user_id", "device_hash", "first_seen", "last_seen"})       # no IP, no place, no browser text
        self.assertNotIn("203.0.113.77", str(q("SELECT * FROM known_devices")) + str(q("SELECT * FROM account_mail_log")))

    def test_only_a_confirmed_address_is_emailed(self):
        c1 = self.client()
        self.signup(c1)
        self.login(self.client(), "newbie")                                   # not confirmed
        self.assertEqual(self.newdevice_mails(), [])
        self.assertEqual(len(self.device_rows()), 2)                          # still remembered, silently

    def test_failed_logins_never_send_email(self):
        self.signup(self.client())
        q("UPDATE users SET email_confirmed_at = NOW()")
        n = len(self.sent)
        for who in ("newbie", "newbie@example.com", "ghost"):
            self.assertEqual(self.login(self.client(), who, "wrong-wrong-1").status_code, 401)
        self.assertEqual(len(self.sent), n)
        self.assertEqual(len(self.device_rows()), 1)

    def test_an_account_from_before_this_feature_records_its_first_login_silently(self):
        self.user(1, "old", "old@example.com", confirmed=True)               # no device rows: made before the feature
        c = self.client()
        self.assertEqual(self.login(c, "old").status_code, 200)
        self.assertEqual(self.newdevice_mails(), [])                          # release day: nobody gets a surprise email
        self.assertEqual(len(self.device_rows(1)), 1)
        self.assertEqual(self.login(self.client(), "old").status_code, 200)    # the NEXT new device does
        self.assertEqual(len(self.newdevice_mails()), 1)

    def test_no_key_means_no_new_login_email_but_devices_are_still_remembered(self):
        self.user(1, "old", "old@example.com", confirmed=True)
        self.login(self.client(), "old")
        with mock.patch.dict(os.environ, {"RESEND_API_KEY": ""}):
            self.assertEqual(self.login(self.client(), "old").status_code, 200)
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.device_rows(1)), 2)

    def test_at_most_three_new_login_emails_a_day(self):
        self.user(1, "old", "old@example.com", confirmed=True)
        self.login(self.client(), "old")                                      # silent first one
        for _ in range(5):
            self.login(self.client(), "old")
        self.assertEqual(len(self.newdevice_mails()), 3)
        q("UPDATE account_mail_log SET sent_at = NOW() - INTERVAL 2 DAY")
        self.login(self.client(), "old")
        self.assertEqual(len(self.newdevice_mails()), 4)                      # a new day, a new allowance

    def test_at_most_twenty_devices_and_a_year_unused_is_dropped(self):
        self.user(1, "old", "old@example.com")
        for i in range(24):
            self.login(self.client(), "old")
        self.assertEqual(len(self.device_rows(1)), 20)
        q("UPDATE known_devices SET last_seen = NOW() - INTERVAL 400 DAY WHERE id IN (SELECT id FROM (SELECT id FROM known_devices ORDER BY id LIMIT 3) t)")
        self.login(self.client(), "old")
        self.assertEqual(len(self.device_rows(1)), 18)                       # 20 - 3 unused for a year + the new one
        newest = q("SELECT MAX(id) AS m FROM known_devices")[0]["m"]
        self.assertIn(newest, [r["id"] for r in self.device_rows(1)])

    def test_the_device_cookie_is_long_random_httponly_secure_samesite_and_only_its_hash_is_stored(self):
        c = self.client()
        self.user(1, "old", "old@example.com")
        r = self.login(c, "old")
        cookies = [h for h in r.headers.getlist("Set-Cookie") if h.startswith("bdev=")]
        self.assertEqual(len(cookies), 1)
        header = cookies[0]
        value = re.match(r"bdev=([^;]+)", header).group(1)
        self.assertGreaterEqual(len(value), 40)
        for flag in ("HttpOnly", "Secure", "SameSite=Lax", "Path=/"):
            self.assertIn(flag, header)
        self.assertRegex(header, r"Max-Age=\d{8}")
        self.assertEqual(self.device_rows(1)[0]["device_hash"], sha(value))
        self.assertNotIn(value, str(q("SELECT * FROM known_devices")))
        session_cookie = [h for h in r.headers.getlist("Set-Cookie") if h.startswith("session=")][0]
        self.assertEqual(("Secure" in session_cookie, "SameSite=Lax" in session_cookie, "HttpOnly" in session_cookie), (True, True, True))   # same flags as the session cookie

    def test_a_junk_device_cookie_is_ignored_and_replaced(self):
        self.user(1, "old", "old@example.com")
        c = self.client()
        c.set_cookie("bdev", "not a good value!!", domain="buyndermarket.com")
        r = self.login(c, "old")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(len(self.device_rows(1)), 1)
        self.assertNotIn("not a good value", str(q("SELECT * FROM known_devices")))

    def test_one_browser_with_two_accounts_knows_each_separately(self):
        self.user(1, "ann", "ann@example.com", confirmed=True)
        self.user(2, "bob", "bob@example.com", confirmed=True)
        self.login(self.client(), "ann")
        c = self.client()
        self.login(c, "ann")                                                   # a 2nd device for ann: email
        self.assertEqual(len(self.newdevice_mails()), 1)
        self.login(c, "bob")                                                   # bob's first login ever: silent, whatever the browser
        self.assertEqual(len(self.newdevice_mails()), 1)
        self.assertEqual(len(self.device_rows(2)), 1)

    # ---------------------------------------------------------------- account deletion
    def test_deleting_an_account_removes_its_confirmation_device_and_mail_rows(self):
        c = self.client()
        self.signup(c)
        self.login(self.client(), "newbie")
        self.assertGreater(q("SELECT COUNT(*) AS n FROM known_devices")[0]["n"], 0)
        uid = q("SELECT id FROM users")[0]["id"]
        self.user(7, "other", "other@example.com")
        self.login(self.client(), "other")
        r = self.post(c, "/delete-account", {"password": PW, "confirm": "DELETE"})
        self.assertEqual(r.status_code, 200, r.get_data())
        for t in TABLES:
            self.assertEqual(q(f"SELECT COUNT(*) AS n FROM {t} WHERE user_id = %s", (uid,))[0]["n"], 0, t)
        self.assertGreater(q("SELECT COUNT(*) AS n FROM known_devices WHERE user_id = 7")[0]["n"], 0)       # somebody else's rows stay
        self.assertGreaterEqual(r.get_json()["deleted"].get("known_devices", 0), 1)


class Test2Before018(Base):
    with018 = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if DB.cfg is not None:
            conn = mysql.connector.connect(**DB.cfg)
            cur = conn.cursor()
            for s in real_schema.stmts(ROOT + "/db/undo/018_login_emails_undo.sql"):
                cur.execute(s)
            conn.commit()
            conn.close()

    def test_signup_login_and_the_flags_work_as_before_without_the_database_change(self):
        c = self.client()
        r = self.post(c, "/signup", {"username": "newbie", "email": "n@example.com", "password": PW})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.sent, [])
        self.assertFalse([h for h in r.headers.getlist("Set-Cookie") if h.startswith("bdev=")])   # no device cookie yet
        for who in ("newbie", "n@example.com"):
            self.assertEqual(self.login(self.client(), who).status_code, 200)
        c = self.client()
        self.login(c, "newbie")
        flags = self.get(c, "/me").get_json()["user"]
        self.assertEqual((flags["email_confirmed"], flags["email_sending"]), (None, False))
        self.assertEqual(self.post(c, "/resend-confirmation", {}).status_code, 503)
        self.assertEqual(self.post(c, "/confirm-email", {"token": "a" * 30}).status_code, 400)
        self.assertEqual(self.get(c, "/confirm-email/status?token=" + "a" * 30).get_json(), {"state": "unknown"})
        self.assertEqual(self.sent, [])

    def test_deleting_an_account_works_without_the_new_tables(self):
        c = self.client()
        self.post(c, "/signup", {"username": "newbie", "email": "n@example.com", "password": PW})
        r = self.post(c, "/delete-account", {"password": PW, "confirm": "DELETE"})
        self.assertEqual(r.status_code, 200, r.get_data())

    def test_failed_and_unknown_logins_still_answer_the_same(self):
        self.user(1, "ann", "ann@example.com")
        a = self.login(self.client(), "ann", "wrong-wrong-1")
        b = self.login(self.client(), "ghost@example.com")
        self.assertEqual((a.status_code, a.get_data()), (b.status_code, b.get_data()))


if __name__ == "__main__":
    unittest.main()
