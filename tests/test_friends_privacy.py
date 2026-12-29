"""More friends checks: what the API shows and hides, and that friendships behave when invites change.
Reuses the fake database from test_friends.py. Run: venv/bin/python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_friends  # noqa: E402


class FriendsPrivacyTest(unittest.TestCase):
    _b = test_friends.FriendsTest
    setUp, tearDown, fresh_app, as_user = _b.setUp, _b.tearDown, _b.fresh_app, _b.as_user   # the same fake database and app

    def befriend(self, token="p"):
        self.st.add_invite(2, token * 32)
        self.as_user(1).post("/invites/accept", json={"token": token * 32})

    def test_revoking_an_invite_does_not_unfriend(self):
        self.befriend()
        self.st.invites[0]["revoked_at"] = self.st.invites[0]["created_at"]         # bob turns his link off afterwards
        self.assertEqual([f["username"] for f in self.as_user(1).get("/friends").get_json()["friends"]], ["bob"])

    def test_inviting_each_other_makes_one_friendship(self):
        self.befriend("a")
        self.st.add_invite(1, "b" * 32)
        again = self.as_user(2).post("/invites/accept", json={"token": "b" * 32}).get_json()
        self.assertTrue(again.get("already") or again.get("success"))
        self.assertEqual(len(self.st.friendships), 1)

    def test_friends_list_has_no_private_fields(self):
        self.befriend()
        friend = self.as_user(1).get("/friends").get_json()["friends"][0]
        self.assertEqual(set(friend), {"id", "username", "since", "shares_collection", "shares_watchlist"})

    def test_not_a_friend_and_not_shared_look_identical(self):
        self.befriend()
        friend_no_share = self.as_user(1).get("/friends/2/collection")
        stranger = self.as_user(3).get("/friends/2/collection")
        self.assertEqual((friend_no_share.status_code, friend_no_share.get_data()), (stranger.status_code, stranger.get_data()))
        nobody = self.as_user(1).get("/friends/99/collection")
        self.assertEqual((nobody.status_code, nobody.get_data()), (stranger.status_code, stranger.get_data()))

    def test_sharing_choices_are_per_person_and_show_live(self):
        self.befriend()
        alice, bob = self.as_user(1), self.as_user(2)
        bob.post("/friends/sharing", json={"share_collection": True, "share_watchlist": True})
        self.assertEqual(alice.get("/friends").get_json()["mine"], {"share_collection": False, "share_watchlist": False})
        row = alice.get("/friends").get_json()["friends"][0]
        self.assertEqual((row["shares_collection"], row["shares_watchlist"]), (True, True))
        bob.post("/friends/sharing", json={"share_collection": False, "share_watchlist": True})
        row = alice.get("/friends").get_json()["friends"][0]
        self.assertEqual((row["shares_collection"], row["shares_watchlist"]), (False, True))
        self.assertEqual(alice.get("/friends/2/collection").status_code, 404)
        self.assertEqual(alice.get("/friends/2/watchlist").status_code, 200)

    def test_cannot_befriend_yourself_or_remove_a_stranger(self):
        self.st.add_invite(1, "s" * 32)
        self.assertEqual(self.as_user(1).post("/invites/accept", json={"token": "s" * 32}).status_code, 400)
        self.assertEqual(self.as_user(1).delete("/friends/3").status_code, 404)
        self.assertEqual(self.st.friendships, [])


if __name__ == "__main__":
    unittest.main()
