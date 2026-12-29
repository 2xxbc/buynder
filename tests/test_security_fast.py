"""Security checks that need no database: weak passwords, cross-site requests, who gets CORS, IPv6 limit keys, the "password changed" email.
Run:  python -m unittest tests.test_security_fast"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402

import password_rules  # noqa: E402
import security_emails  # noqa: E402

PUBLIC = "https://buyndermarket.com"
ANY_PW = "abcdefgh"          # made up, for the tests


class WeakPasswords(unittest.TestCase):
    def test_very_common_passwords_are_refused(self):
        for pw in ("password", "Password1", "PASSWORD123", "12345678", "qwertyui", "iloveyou", "pokemon123", "Pikachu1", "abcdefgh", "11111111", "aaaaaaaa", "87654321", "  password  "):
            self.assertEqual(password_rules.problem(pw), password_rules.TOO_COMMON, pw)

    def test_a_password_equal_to_the_username_or_email_is_refused(self):
        self.assertEqual(password_rules.problem("Trainer_Red", "trainer_red", "x@example.com"), password_rules.SAME_AS_ACCOUNT)
        self.assertEqual(password_rules.problem("ash.ketchum@example.com", "ash", "ash.ketchum@example.com"), password_rules.SAME_AS_ACCOUNT)
        self.assertEqual(password_rules.problem("ash.ketchum", "ash", "ash.ketchum@example.com"), password_rules.SAME_AS_ACCOUNT)   # the part before the @

    def test_ordinary_strong_passwords_are_fine(self):
        for pw in ("correct horse battery", "Xk9#mPq2vLw", "my dog likes 7 apples", "Blue-Tractor-Lamp-42"):
            self.assertIsNone(password_rules.problem(pw, "ash", "ash@example.com"), pw)

    def test_the_rule_set_is_a_local_list(self):
        self.assertGreater(len(password_rules.COMMON), 250)
        self.assertTrue(all(len(w) >= 8 for w in password_rules.COMMON))


class AppRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()

    def test_new_password_problem_has_the_old_length_rules_and_the_new_ones(self):
        f = self.m.new_password_problem
        self.assertEqual(f("short"), "Password must be at least 8 characters")
        self.assertIn("too long", f("x" * 80))
        self.assertEqual(f("password1"), password_rules.TOO_COMMON)
        self.assertEqual(f("sameasname", "SameAsName", "a@b.co"), password_rules.SAME_AS_ACCOUNT)
        self.assertIsNone(f("a perfectly fine one"))


class CrossSite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()
        cls.m.limiter.enabled = False

    def post(self, origin=None, tunnel=False, path="/logout"):
        headers = {}
        if origin is not None:
            headers["Origin"] = origin
        env = {"REMOTE_ADDR": "192.168.1.50"}
        if tunnel:
            env["REMOTE_ADDR"] = "127.0.0.1"
            headers["CF-Connecting-IP"] = "203.0.113.9"
        return self.m.app.test_client().post(path, headers=headers, environ_overrides=env, base_url=PUBLIC)

    def test_a_change_with_a_foreign_origin_is_refused(self):
        for tunnel in (False, True):
            r = self.post("https://evil.example", tunnel)
            self.assertEqual(r.status_code, 403, tunnel)
            self.assertIn("another website", r.get_json()["error"])
        self.assertEqual(self.post("null").status_code, 403)                    # a sandboxed page sends Origin: null
        self.assertEqual(self.post("https://buyndermarket.com.evil.example").status_code, 403)
        self.assertEqual(self.post("http://buyndermarket.com").status_code, 403)  # the public site is https only

    def test_our_own_pages_and_requests_without_origin_pass_the_guard(self):
        # /logout needs a login, so "passed the guard" shows as the normal 401, not our 403
        for origin in (PUBLIC, "https://www.buyndermarket.com", None):
            for tunnel in (False, True):
                self.assertEqual(self.post(origin, tunnel).status_code, 401, (origin, tunnel))

    def test_the_lan_dev_pages_work_directly_but_not_through_the_tunnel(self):
        lan = "http://localhost:5173"
        self.assertEqual(self.post(lan, tunnel=False).status_code, 401)
        r = self.post(lan, tunnel=True)
        self.assertEqual(r.status_code, 403)

    def test_all_changing_methods_are_guarded_and_reads_are_not(self):
        c = self.m.app.test_client()
        for method in ("post", "put", "patch", "delete"):
            r = getattr(c, method)("/me", headers={"Origin": "https://evil.example"}, base_url=PUBLIC)
            self.assertEqual(r.status_code, 403, method)
        self.assertEqual(c.get("/me", headers={"Origin": "https://evil.example"}, base_url=PUBLIC).status_code, 200)

    def cors(self, origin, tunnel):
        headers = {"Origin": origin}
        env = {"REMOTE_ADDR": "192.168.1.50"}
        if tunnel:
            env["REMOTE_ADDR"] = "127.0.0.1"
            headers["CF-Connecting-IP"] = "203.0.113.9"
        return self.m.app.test_client().get("/me", headers=headers, environ_overrides=env, base_url=PUBLIC).headers.get("Access-Control-Allow-Origin")

    def test_through_the_tunnel_only_the_public_https_origins_get_cors(self):
        self.assertEqual(self.cors(PUBLIC, True), PUBLIC)
        self.assertEqual(self.cors("https://www.buyndermarket.com", True), "https://www.buyndermarket.com")
        self.assertIsNone(self.cors("http://localhost:5173", True), "a LAN origin must not be answered through the tunnel")
        self.assertEqual(self.cors("http://localhost:5173", False), "http://localhost:5173")      # direct dev requests still work
        self.assertIsNone(self.cors("https://evil.example", True))
        self.assertIsNone(self.cors("https://evil.example", False))

    def test_a_preflight_for_a_lan_origin_through_the_tunnel_gets_no_permission(self):
        r = self.m.app.test_client().options("/login", headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST",
                                                                "CF-Connecting-IP": "203.0.113.9"},
                                              environ_overrides={"REMOTE_ADDR": "127.0.0.1"}, base_url=PUBLIC)
        self.assertIsNone(r.headers.get("Access-Control-Allow-Origin"))
        self.assertIsNone(r.headers.get("Access-Control-Allow-Credentials"))


class Ipv6Keys(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()

    def test_an_ipv6_visitor_counts_by_their_64(self):
        f = self.m.limit_address
        self.assertEqual(f("2001:db8:1:2:aaaa:bbbb:cccc:dddd"), f("2001:db8:1:2:1111:2222:3333:4444"))
        self.assertNotEqual(f("2001:db8:1:2::1"), f("2001:db8:1:3::1"))
        self.assertEqual(f("2001:db8:1:2:aaaa:bbbb:cccc:dddd"), "2001:db8:1:2::/64")

    def test_ipv4_stays_itself_and_mapped_ipv4_counts_as_ipv4(self):
        self.assertEqual(self.m.limit_address("203.0.113.9"), "203.0.113.9")
        self.assertEqual(self.m.limit_address("::ffff:203.0.113.9"), "203.0.113.9")

    def test_client_ip_uses_it_for_direct_and_tunnel_requests(self):
        with self.m.app.test_request_context("/", environ_overrides={"REMOTE_ADDR": "2001:db8:5:6:7:8:9:a"}):
            self.assertEqual(self.m.client_ip(), "2001:db8:5:6::/64")
        with self.m.app.test_request_context("/", environ_overrides={"REMOTE_ADDR": "127.0.0.1"}, headers={"CF-Connecting-IP": "2001:db8:5:6:ffff::1"}):
            self.assertEqual(self.m.client_ip(), "2001:db8:5:6::/64")
        with self.m.app.test_request_context("/", environ_overrides={"REMOTE_ADDR": "127.0.0.1"}, headers={"CF-Connecting-IP": "garbage"}):
            self.assertEqual(self.m.client_ip(), "127.0.0.1")           # as before: junk is ignored


class PasswordChangedEmail(unittest.TestCase):
    def test_wording_and_no_login_link(self):
        msg = security_emails.build_password_changed_email("a@example.com")
        self.assertEqual(msg["subject"], "Your Buynder password was changed")
        self.assertEqual(msg["to"], ["a@example.com"])
        for part in (msg["text"], msg["html"]):
            self.assertNotIn("token", part.lower())
            self.assertNotIn("?", part.replace("?token", ""))             # no query string / one-click link
            self.assertIn("If it was not you", part)
            self.assertIn("/forgot-password", part)
        self.assertNotIn("username", msg["text"].lower())

    def test_nothing_is_sent_without_a_key_and_a_failure_never_raises(self):
        with mock.patch.dict(os.environ, {"RESEND_API_KEY": ""}), mock.patch.object(security_emails.mailer, "background") as bg:
            security_emails.password_changed("a@example.com")
            bg.assert_not_called()
        with mock.patch.dict(os.environ, {"RESEND_API_KEY": "k"}), mock.patch.object(security_emails.mailer, "background", side_effect=RuntimeError("boom")):
            security_emails.password_changed("a@example.com")             # must not raise


WEIRD_BODIES = [[], [1, 2], "text", 42, None, {"username": 5, "password": 7, "email": ["a"], "token": {"x": 1}, "website": 3},
                {"username": ["a"], "password": {"b": 1}}, {"username": None, "password": None, "email": None, "token": None},
                {"username": True, "password": 1.5, "email": 12, "current_password": 3, "new_password": [], "confirm": 9, "notes": 4, "items": "x"}]


class StrangeJson(unittest.TestCase):
    """Wrong types in a JSON body must give a clean 4xx, never a 500, on every route that changes something."""
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()
        cls.m.limiter.enabled = False

    def test_login_and_signup_and_the_rest_never_crash(self):
        c = self.m.app.test_client()
        bad = []
        fake = mock.MagicMock()
        cur = fake.cursor.return_value
        cur.fetchone.return_value = None
        cur.fetchall.return_value = []
        cur.rowcount = 0
        cur.lastrowid = 0
        patcher = mock.patch("mysql.connector.connect", return_value=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        for rule in self.m.app.url_map.iter_rules():
            for method in sorted(rule.methods & {"POST", "PUT", "PATCH", "DELETE"}):
                path = rule.rule
                for conv in ("<int:", "<path:", "<"):
                    pass
                import re
                path = re.sub(r"<int:\w+>", "1", path)
                path = re.sub(r"<(?:path:)?\w+>", "abc", path)
                for body in WEIRD_BODIES:
                    r = c.open(path, method=method, json=body, base_url=PUBLIC)
                    if r.status_code >= 500 and r.status_code != 503:      # 503 = "not available yet" (feature switched off)
                        bad.append((method, rule.rule, repr(body)[:40], r.status_code))
        self.assertEqual(bad, [])

    def test_login_with_a_number_list_or_object_is_a_clean_400(self):
        c = self.m.app.test_client()
        for body in WEIRD_BODIES:
            r = c.post("/login", json=body, base_url=PUBLIC)
            self.assertIn(r.status_code, (400, 401), repr(body))
        self.assertEqual(c.post("/login", json={"username": 5, "password": ANY_PW}, base_url=PUBLIC).status_code, 400)

    def test_the_shared_helper(self):
        import json_input
        with self.m.app.test_request_context("/", method="POST", json=[1]):
            self.assertEqual(json_input.body(), {})
        with self.m.app.test_request_context("/", method="POST", data="{oops", content_type="application/json"):
            self.assertEqual(json_input.body(), {})
        self.assertEqual(json_input.text({"a": 5}, "a"), "")
        self.assertEqual(json_input.text({"a": " x "}, "a", strip=True), "x")
        self.assertEqual(json_input.text([1], "a"), "")


class PokeTraceSpending(unittest.TestCase):
    """Who may still spend PokeTrace requests: a daily cap per address, and a reserve that logged-out visitors hit first."""
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()

    def setUp(self):
        import tempfile
        import pt_budget
        self.pb = pt_budget
        self.tmp = tempfile.mkdtemp()
        for p in (mock.patch.object(pt_budget, "STATE_DIR", self.tmp), mock.patch.dict(os.environ, {"POKETRACE_API_KEY": "k"})):
            p.start()
            self.addCleanup(p.stop)
        pt_budget._LOOK.update(at=0.0, left=None)
        self.m.PT_CACHE.clear()
        self.m.limiter.enabled = False
        self.m.limiter.reset()

    def reply(self, left):
        return mock.Mock(status_code=200, headers={"x-ratelimit-remaining": str(left)}, json=lambda: {"data": [], "pagination": {}})

    def set_left(self, n):
        self.pb.record(self.reply(n))
        self.pb._LOOK.update(at=0.0, left=None)           # make it read the file, like another worker would

    def search(self, ip="9.9.9.9"):
        return self.m.app.test_client().get("/poketrace-search/pikachu", base_url=PUBLIC, environ_overrides={"REMOTE_ADDR": ip})

    def test_the_number_is_shared_through_a_file_and_yesterdays_is_ignored(self):
        self.assertIsNone(self.pb.left())
        self.set_left(1234)
        self.assertEqual(self.pb.left(), 1234)
        import json
        with open(os.path.join(self.tmp, "pt_remaining.json"), "w") as f:
            json.dump({"day": "2001-01-01", "left": 3}, f)
        self.pb._LOOK.update(at=0.0, left=None)
        self.assertIsNone(self.pb.left())                  # an old day's number says nothing about today

    def test_visitors_stop_first_then_members(self):
        self.assertFalse(self.pb.blocked(False))           # unknown: nothing is blocked
        self.set_left(3000)
        self.assertEqual((self.pb.blocked(False), self.pb.blocked(True)), (False, False))
        self.set_left(1999)
        self.assertEqual((self.pb.blocked(False), self.pb.blocked(True)), (True, False))
        self.set_left(499)
        self.assertEqual((self.pb.blocked(False), self.pb.blocked(True)), (True, True))

    def test_a_visitor_search_spends_nothing_when_the_reserve_is_reached(self):
        self.set_left(1500)
        with mock.patch.object(self.m.requests, "get") as get:
            r = self.search()
        get.assert_not_called()
        self.assertEqual((r.status_code, r.get_json()["error"]), (503, self.m.PAUSED_MESSAGE))

    def test_with_enough_left_the_search_goes_to_pokertrace_and_records_the_number(self):
        self.set_left(5000)
        with mock.patch.object(self.m.requests, "get", return_value=self.reply(4999)) as get:
            r = self.search()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(get.call_count, 1)
        self.assertEqual(self.pb.left(), 4999)

    def test_answers_from_our_cache_are_still_served_when_paused(self):
        self.set_left(10)
        key = ("/cards", tuple(sorted({"search": "pikachu", "market": "US", "limit": self.m.SEARCH_LIMIT}.items())))
        self.m.PT_CACHE[key] = (9e12, {"data": [], "pagination": {}})
        with mock.patch.object(self.m.requests, "get") as get:
            r = self.search()
        get.assert_not_called()
        self.assertEqual(r.status_code, 200)

    def test_the_card_pages_and_save_also_stop_when_paused(self):
        self.set_left(1000)
        c = self.m.app.test_client()
        cid = "11111111-2222-3333-4444-555555555555"
        with mock.patch.object(self.m.requests, "get") as get:
            for path in (f"/public-card/{cid}", f"/card-prices/{cid}"):
                r = c.get(path, base_url=PUBLIC)
                self.assertEqual(r.status_code, 503, path)
        get.assert_not_called()

    def test_the_daily_cap_is_3000_and_stops_the_next_one(self):
        self.assertEqual((self.m.ANON_DAILY_PT, self.m.MEMBER_DAILY_PT), (3000, 3000))
        self.m.limiter.enabled = True
        try:
            with mock.patch.object(self.m, "ANON_DAILY_PT", 3), mock.patch.object(self.m, "search_cards", lambda *a, **k: {"results": []}):
                codes = [self.search("10.5.5.5").status_code for _ in range(5)]
                self.assertEqual(codes, [200, 200, 200, 429, 429])
                self.assertEqual(self.search("10.5.5.6").status_code, 200)          # another address is fine
        finally:
            self.m.limiter.enabled = False


if __name__ == "__main__":
    unittest.main()
