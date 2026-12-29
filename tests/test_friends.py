"""friends.py (invite links and friends) with a small in-memory fake database, in its own tiny Flask app.
Run: venv/bin/python -m unittest discover -s tests"""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from flask import Flask
from flask_login import LoginManager, UserMixin

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import friends  # noqa: E402

utcnow = lambda: datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: E731
USERS = {1: "alice", 2: "bob", 3: "cara"}


class U(UserMixin):
    def __init__(self, uid):
        self.id = uid


class State:
    """The three friends tables, as Python lists."""
    def __init__(self, ready=True):
        self.ready, self.invites, self.friendships, self.sharing, self.next = ready, [], [], {}, 1

    def add_invite(self, owner, token, days=7, uses=0, max_uses=5, revoked=False):
        row = {"id": self.next, "owner_id": owner, "token": token, "created_at": utcnow(),
               "expires_at": utcnow() + timedelta(days=days), "revoked_at": utcnow() if revoked else None,
               "uses": uses, "max_uses": max_uses}
        self.next += 1
        self.invites.append(row)
        return row


class Cur:
    def __init__(self, st):
        self.st, self.rows, self.rowcount, self.lastrowid = st, [], 0, 0

    def execute(self, sql, a=()):
        st, q = self.st, " ".join(sql.split())
        self.rows, self.rowcount = [], 0
        if "information_schema.tables" in q:
            self.rows = [{"n": 3 if st.ready else 0}]
        elif q.startswith("SELECT COUNT(*) AS n FROM invite_links"):
            now = utcnow()
            self.rows = [{"n": sum(1 for i in st.invites if i["owner_id"] == a[0] and not i["revoked_at"] and i["expires_at"] > now and i["uses"] < i["max_uses"])}]
        elif q.startswith("INSERT INTO invite_links"):
            row = st.add_invite(a[0], a[1], max_uses=a[4])
            row["expires_at"] = a[3]
            self.lastrowid = row["id"]
        elif q.startswith("SELECT id, token, created_at"):
            self.rows = [i for i in reversed(st.invites) if i["owner_id"] == a[0]]
        elif q.startswith("UPDATE invite_links SET revoked_at"):
            for i in st.invites:
                if i["id"] == a[0] and i["owner_id"] == a[1] and not i["revoked_at"]:
                    i["revoked_at"] = utcnow()
                    self.rowcount = 1
        elif q.startswith("SELECT i.expires_at") or q.startswith("SELECT i.id, i.owner_id"):
            for i in st.invites:
                if i["token"] == a[0]:
                    self.rows = [dict(i, username=USERS[i["owner_id"]])]
        elif q.startswith("SELECT id FROM friendships"):
            self.rows = [{"id": 1}] if (a[0], a[1]) in [(f["user_low"], f["user_high"]) for f in st.friendships] else []
        elif q.startswith("UPDATE invite_links SET uses"):
            for i in st.invites:
                if i["id"] == a[0] and not i["revoked_at"] and i["expires_at"] > utcnow() and i["uses"] < i["max_uses"]:
                    i["uses"] += 1
                    self.rowcount = 1
        elif q.startswith("INSERT INTO friendships"):
            if (a[0], a[1]) in [(f["user_low"], f["user_high"]) for f in st.friendships]:
                raise friends.mysql.connector.IntegrityError("dup")
            st.friendships.append({"user_low": a[0], "user_high": a[1], "invite_id": a[2], "created_at": utcnow()})
        elif q.startswith("SELECT u.id, u.username, f.created_at"):
            me = a[0]
            for f in st.friendships:
                if me in (f["user_low"], f["user_high"]):
                    other = f["user_high"] if f["user_low"] == me else f["user_low"]
                    s = st.sharing.get(other, (0, 0))
                    self.rows.append({"id": other, "username": USERS[other], "created_at": f["created_at"],
                                      "share_collection": s[0], "share_watchlist": s[1]})
        elif q.startswith("SELECT share_collection, share_watchlist FROM friend_sharing"):
            s = st.sharing.get(a[0])
            self.rows = [{"share_collection": s[0], "share_watchlist": s[1]}] if s else []
        elif q.startswith("INSERT INTO friend_sharing"):
            st.sharing[a[0]] = (a[1], a[2])
        elif q.startswith("DELETE FROM friendships"):
            before = len(st.friendships)
            st.friendships = [f for f in st.friendships if (f["user_low"], f["user_high"]) != (a[0], a[1])]
            self.rowcount = before - len(st.friendships)
        elif q.startswith("DELETE FROM friend_requests"):                  # old requests between the two are forgotten (tested in test_friend_requests)
            pass
        elif q.startswith("UPDATE trade_offers"):                          # open trade offers between two people are closed when they unfriend (tested in test_friend_trades)
            self.rowcount = 0
        elif q.startswith("SELECT u.username, s."):
            s = st.sharing.get(a[0], (0, 0))
            self.rows = [{"username": USERS[a[0]], "shared": s[0] if "share_collection" in q else s[1]}]
        elif q.startswith("SELECT p.name") or "FROM collection c" in q:
            self.rows = []
        else:
            raise AssertionError("fake DB doesn't know: " + q[:80])

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class Conn:
    def __init__(self, st):
        self.st = st

    def cursor(self, dictionary=False, buffered=False):
        return Cur(self.st)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class NoLimit:
    def limit(self, rule):
        return lambda fn: fn


class FriendsTest(unittest.TestCase):
    def setUp(self):
        self.st = State()
        self.app = self.fresh_app()
        self.patch = mock.patch.object(friends.mysql.connector, "connect", side_effect=lambda **k: Conn(self.st))
        self.patch.start()

    def fresh_app(self):
        app = Flask(__name__)
        app.secret_key = "t"
        lm = LoginManager(app)
        lm.user_loader(lambda uid: U(int(uid)))
        value_item = lambda row, honest: dict(row, current_price=None)       # noqa: E731
        friends.init_app(app, db_config={}, limiter=NoLimit(), server_error=lambda w: "boom",
                         value_sql=lambda cur, p, c: ("1 AS x", "", True), value_item=value_item)
        return app

    def tearDown(self):
        self.patch.stop()

    def as_user(self, uid):
        c = self.app.test_client()
        with c.session_transaction() as s:
            s["_user_id"], s["_fresh"] = str(uid), True
        return c

    def test_create_list_revoke(self):
        a = self.as_user(1)
        r = a.post("/invites", json={"days": 3, "max_uses": 2})
        self.assertEqual(r.status_code, 200)
        token = r.get_json()["token"]
        self.assertEqual(len(token), 32)
        listed = a.get("/invites").get_json()["invites"]
        self.assertEqual((listed[0]["state"], listed[0]["max_uses"]), ("active", 2))
        self.assertEqual(self.as_user(2).post(f"/invites/{listed[0]['id']}/revoke").status_code, 404)   # not theirs
        self.assertEqual(a.post(f"/invites/{listed[0]['id']}/revoke").status_code, 200)
        self.assertEqual(a.get("/invites").get_json()["invites"][0]["state"], "off")

    def test_invite_limits(self):
        a = self.as_user(1)
        for body in ({"days": 0}, {"days": 31}, {"max_uses": 0}, {"max_uses": 21}, {"days": "x"}):
            self.assertEqual(a.post("/invites", json=body).status_code, 400, body)
        for _ in range(5):
            self.assertEqual(a.post("/invites", json={}).status_code, 200)
        r = a.post("/invites", json={})
        self.assertEqual(r.status_code, 400)
        self.assertIn("5 active", r.get_json()["error"])

    def test_public_invite_page_says_who(self):
        self.st.add_invite(1, "a" * 32)
        c = self.app.test_client()
        self.assertEqual(c.get("/invite/" + "a" * 32).get_json(), {"valid": True, "inviter": "alice"})
        for tok in ("b" * 32, "short", "Z" * 32):
            self.assertFalse(c.get("/invite/" + tok).get_json()["valid"], tok)

    def test_invalid_states_all_look_the_same(self):
        self.st.add_invite(1, "e" * 32, days=-1)
        self.st.add_invite(1, "r" * 32, revoked=True)
        self.st.add_invite(1, "u" * 32, uses=5, max_uses=5)
        c = self.app.test_client()
        answers = {c.get("/invite/" + t * 32).get_data() for t in "eru"}
        self.assertEqual(len(answers), 1)                                  # no hint which one it was
        for t in "eru":
            self.assertEqual(self.as_user(2).post("/invites/accept", json={"token": t * 32}).status_code, 400)
        self.assertEqual(self.st.friendships, [])

    def test_accept_makes_friends_once(self):
        inv = self.st.add_invite(2, "c" * 32, max_uses=2)
        bob_link = self.as_user(1).post("/invites/accept", json={"token": "c" * 32})
        self.assertEqual(bob_link.get_json(), {"success": True, "friend": "bob"})
        self.assertEqual([(f["user_low"], f["user_high"]) for f in self.st.friendships], [(1, 2)])
        again = self.as_user(1).post("/invites/accept", json={"token": "c" * 32}).get_json()
        self.assertTrue(again["already"])
        self.assertEqual(inv["uses"], 1)                                   # a repeat doesn't use up the link
        self.assertEqual(self.as_user(2).post("/invites/accept", json={"token": "c" * 32}).status_code, 400)   # own link

    def test_use_limit(self):
        self.st.add_invite(1, "d" * 32, max_uses=1)
        self.assertEqual(self.as_user(2).post("/invites/accept", json={"token": "d" * 32}).status_code, 200)
        self.assertEqual(self.as_user(3).post("/invites/accept", json={"token": "d" * 32}).status_code, 400)

    def test_friends_list_sharing_and_views(self):
        self.st.add_invite(2, "f" * 32)
        alice, bob = self.as_user(1), self.as_user(2)
        alice.post("/invites/accept", json={"token": "f" * 32})
        listed = alice.get("/friends").get_json()
        self.assertEqual([(f["username"], f["shares_collection"], f["shares_watchlist"]) for f in listed["friends"]], [("bob", False, False)])
        self.assertEqual(alice.get("/friends/2/collection").status_code, 404)          # off by default
        self.assertEqual(bob.post("/friends/sharing", json={"share_collection": True, "share_watchlist": False}).status_code, 200)
        self.assertEqual(alice.get("/friends/2/collection").status_code, 200)
        self.assertEqual(alice.get("/friends/2/watchlist").status_code, 404)           # only what they chose
        self.assertEqual(self.as_user(3).get("/friends/2/collection").status_code, 404)  # not a friend
        self.assertEqual(bob.get("/friends/1/collection").status_code, 404)             # alice shares nothing
        self.assertEqual(alice.post("/friends/sharing", json={"share_collection": "yes", "share_watchlist": 1}).status_code, 400)

    def test_remove_friend_both_sides(self):
        self.st.add_invite(2, "g" * 32)
        alice, bob = self.as_user(1), self.as_user(2)
        alice.post("/invites/accept", json={"token": "g" * 32})
        bob.post("/friends/sharing", json={"share_collection": True, "share_watchlist": True})
        self.assertEqual(bob.delete("/friends/1").status_code, 200)
        self.assertEqual(alice.get("/friends").get_json()["friends"], [])
        self.assertEqual(alice.get("/friends/2/collection").status_code, 404)           # access ends with the friendship
        self.assertEqual(bob.delete("/friends/1").status_code, 404)

    def test_needs_login(self):
        c = self.app.test_client()
        for method, path in (("get", "/invites"), ("post", "/invites"), ("get", "/friends"), ("post", "/invites/accept"),
                             ("get", "/friends/2/collection"), ("delete", "/friends/2")):
            self.assertEqual(getattr(c, method)(path).status_code, 401, path)

    def test_without_the_tables_nothing_breaks(self):
        self.st.ready = False
        a = self.as_user(1)
        self.assertEqual(a.get("/friends").get_json()["friends"], [])
        self.assertEqual(a.post("/invites", json={}).status_code, 503)
        self.assertEqual(self.app.test_client().get("/invite/" + "a" * 32).status_code, 503)


if __name__ == "__main__":
    unittest.main()
