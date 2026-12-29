"""More share-link checks: what a link exposes, who can create or revoke, and that tokens differ.
Reuses the fake database from test_shares.py. Run: venv/bin/python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_shares  # noqa: E402


class SharesMoreTest(unittest.TestCase):
    _b = test_shares.SharesTest
    setUp, tearDown, client = _b.setUp, _b.tearDown, _b.client

    def test_watchlist_only_appears_when_the_owner_included_it(self):
        self.db.link("w" * 40, include_watchlist=0)
        body = self.client().get("/shared/" + "w" * 40).get_json()
        self.assertFalse(body.get("watchlist"))
        self.db.link("x" * 40, include_watchlist=1)
        self.assertTrue(self.client().get("/shared/" + "x" * 40).get_json()["watchlist"])

    def test_nothing_private_in_the_public_answer(self):
        self.db.link("n" * 40, include_watchlist=1)
        body = self.client().get("/shared/" + "n" * 40).get_json()
        text = str(body).lower()
        for secret in ("email", "password", "user_id", "owner_id"):
            self.assertNotIn(secret, text)
        for card in body["watchlist"]:
            self.assertNotIn("price_paid", card)

    def test_creating_and_listing_need_login(self):
        c = self.client()
        self.assertEqual(c.post("/create-share", json={"expires": "7d"}).status_code, 401)
        self.assertEqual(c.get("/my-shares").status_code, 401)
        self.assertEqual(c.post("/revoke-share/1").status_code, 401)

    def test_each_new_link_has_its_own_long_token(self):
        a = self.client(1)
        tokens = {a.post("/create-share", json={"expires": "7d"}).get_json()["token"] for _ in range(3)}
        self.assertEqual(len(tokens), 3)
        self.assertTrue(all(len(t) >= 40 for t in tokens))

    def test_revoking_twice_is_harmless_and_keeps_it_dead(self):
        link = self.db.link("d" * 40)
        a = self.client(1)
        self.assertEqual(a.post(f"/revoke-share/{link['id']}").status_code, 200)
        a.post(f"/revoke-share/{link['id']}")
        self.assertTrue(self.client().get("/shared/" + "d" * 40).get_json()["inactive"])

    def test_a_revoked_link_stays_off_even_for_a_returning_viewer(self):
        link = self.db.link("g" * 40)
        self.assertEqual(self.client(2).get("/shared/" + "g" * 40).status_code, 200)
        self.client(1).post(f"/revoke-share/{link['id']}")
        self.assertEqual(self.client(2).get("/shared/" + "g" * 40).status_code, 404)

    def test_a_guest_cannot_see_who_else_looked(self):
        link = self.db.link("h" * 40)
        self.client(2).get("/shared/" + "h" * 40)
        self.assertEqual(self.client().get(f"/share-viewers/{link['id']}").status_code, 401)


if __name__ == "__main__":
    unittest.main()
