"""api.buyndermarket.com goes through the tunnel straight to Flask (not through Caddy), so Flask adds the basic
safety headers there. Everywhere else Caddy does it, and Flask must not add a second copy."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402

API = "api.buyndermarket.com"
TUNNEL = {"CF-Connecting-IP": "203.0.113.9"}
HSTS = "Strict-Transport-Security"


class ApiHostHeaders(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = load_app().app.test_client()

    def get(self, host, **headers):
        return self.client.get("/", base_url=f"http://{host}", headers={**TUNNEL, **headers}).headers

    def test_api_host_over_https(self):
        h = self.get(API, **{"Cf-Visitor": '{"scheme":"https"}', "X-Forwarded-Proto": "https"})
        self.assertEqual(h["X-Content-Type-Options"], "nosniff")
        self.assertEqual(h["X-Frame-Options"], "DENY")
        self.assertEqual(h[HSTS], "max-age=15552000")

    def test_no_hsts_over_http(self):
        h = self.get(API, **{"Cf-Visitor": '{"scheme":"http"}', "X-Forwarded-Proto": "http"})
        self.assertNotIn(HSTS, h)
        self.assertEqual(h["X-Frame-Options"], "DENY")

    def test_other_names_get_them_from_caddy_not_twice(self):
        for host in ("buyndermarket.com", "localhost:5050", "10.9.8.7:5050"):
            h = self.get(host, **{"Cf-Visitor": '{"scheme":"https"}'})
            for name in ("X-Content-Type-Options", "X-Frame-Options", HSTS):
                self.assertNotIn(name, h, host)


if __name__ == "__main__":
    unittest.main()
