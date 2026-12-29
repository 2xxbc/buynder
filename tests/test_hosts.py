"""The API trusts this machine's own addresses (read at startup) as dev hosts: CORS and the cookie rule.
Run:  venv/bin/python -m unittest tests.test_hosts -v"""
import unittest

from appload import load_app


class HostsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app(own_hosts={"10.9.8.7", "testbox.local"}, dev_hosts="10.1.1.1")
        cls.client = cls.app.app.test_client()

    def test_dev_hosts_merge(self):
        self.assertEqual(self.app.DEV_HOSTS, {"localhost", "10.9.8.7", "testbox.local", "10.1.1.1"})

    def cors(self, origin):
        r = self.client.get("/", headers={"Origin": origin})
        return r.headers.get("Access-Control-Allow-Origin")

    def test_cors_allows_own_addresses(self):
        for origin in ("http://testbox.local:5173", "http://10.9.8.7:5173", "http://10.9.8.7:5180",
                       "http://10.1.1.1:5173", "https://buyndermarket.com"):
            self.assertEqual(self.cors(origin), origin)

    def test_cors_refuses_others(self):
        for origin in ("http://evil.example:5173", "http://10.9.8.8:5173", "http://testbox.local:9999"):
            self.assertIsNone(self.cors(origin))

    def test_cookie_not_secure_on_own_lan_name(self):
        with self.app.app.test_request_context("/", base_url="http://testbox.local:5051"):
            self.assertFalse(self.app.app.session_interface.get_cookie_secure(self.app.app))
        with self.app.app.test_request_context("/", base_url="http://other.local:5051"):
            self.assertTrue(self.app.app.session_interface.get_cookie_secure(self.app.app))   # COOKIE_SECURE=true


if __name__ == "__main__":
    unittest.main()
