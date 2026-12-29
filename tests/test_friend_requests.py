"""Friend requests by username on a real (throwaway) MySQL with the real tables: every rule, the same moment from two
sides, a third person, the limits, account deletion, migration 019 twice and its undo, and the username rule at signup."""
import os
import sys
import threading
import unittest
from unittest import mock

import bcrypt
import mysql.connector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
from tempdb import TempDb  # noqa: E402
import realschema  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = TempDb()
CFG = None
PW = "pw-123456"
ANN, BO, CY = 1, 2, 3
NAMES = {1: "ann", 2: "bo", 3: "cy"}
UNKNOWN = "No one has that username. Check the spelling."
TABLES = ("friend_requests", "friend_blocks", "friend_request_sends", "friendships", "invite_links", "friend_sharing")


def q(sql, args=()):
    c = mysql.connector.connect(**CFG)
    cur = c.cursor(dictionary=True)
    cur.execute(sql, args)
    rows = cur.fetchall() if cur.description else []
    c.commit()
    c.close()
    return rows


def run_file(*parts):
    for st in realschema.statements(os.path.join(ROOT, *parts)):
        q(st)


def setUpModule():
    global CFG
    try:
        CFG = DB.start()
    except Exception:
        DB.stop()
        raise
    if CFG is not None:
        realschema.load(CFG)


def tearDownModule():
    DB.stop()


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        if CFG is None:
            self.skipTest("mysqld is not installed")
        for t in TABLES:
            q(f"DELETE FROM {t}")
        q("DELETE FROM users")
        h = bcrypt.hashpw(PW.encode(), bcrypt.gensalt(4)).decode()
        for i, n in NAMES.items():
            q("INSERT INTO users (id, username, email, password_hash) VALUES (%s, %s, %s, %s)", (i, n, f"{n}@x.com", h))
        import friend_requests
        import friends
        self.fr = friend_requests
        self.app.db_config = CFG
        friends.ctx["db_config"] = friend_requests.ctx["db_config"] = CFG
        users = {i: self.app.User(i, n, f"{n}@x.com") for i, n in NAMES.items()}
        p = mock.patch.object(self.app, "load_user", side_effect=lambda uid: users.get(int(uid)))
        p.start()
        self.addCleanup(p.stop)
        self.clients = {}

    def client(self, uid):
        if uid not in self.clients:
            c = self.app.app.test_client()
            with c.session_transaction() as s:
                s["_user_id"] = str(uid)
                s["_fresh"] = True
            self.clients[uid] = c
        return self.clients[uid]

    def send(self, uid, name):
        return self.client(uid).post("/friend-requests", json={"username": name})

    def page(self, uid):
        return self.client(uid).get("/friend-requests").get_json()

    def act(self, uid, request_id, what):
        return self.client(uid).post(f"/friend-requests/{request_id}/{what}")

    def ask(self, a=ANN, b=BO):
        """a asks b; returns the request's id as b sees it."""
        self.assertEqual(self.send(a, NAMES[b]).status_code, 200)
        return next(r["id"] for r in self.page(b)["incoming"] if r["username"] == NAMES[a])

    def are_friends(self, a=ANN, b=BO):
        return bool(q("SELECT id FROM friendships WHERE user_low = %s AND user_high = %s", tuple(sorted((a, b)))))

    def age(self, days, column="created_at"):
        q(f"UPDATE friend_requests SET {column} = {column} - INTERVAL %s DAY", (days,))

    def together(self, *calls):
        """Run the calls at the same moment, each on its own thread; returns their responses."""
        barrier, out = threading.Barrier(len(calls)), [None] * len(calls)

        def go(i):
            barrier.wait()
            out[i] = calls[i]()
        threads = [threading.Thread(target=go, args=(i,)) for i in range(len(calls))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        return out


class Flow(Base):
    def test_ask_accept_and_nothing_is_shared(self):
        res = self.send(ANN, "  BO ")
        self.assertEqual(res.get_json(), {"success": True, "friends": False, "message": "Request sent to bo."})
        self.assertEqual([r["username"] for r in self.page(ANN)["outgoing"]], ["bo"])
        inc = self.page(BO)["incoming"]
        self.assertEqual(set(inc[0]), {"id", "username", "sent"})
        self.assertEqual(self.client(BO).get("/friend-requests/count").get_json(), {"incoming": 1})
        self.assertEqual(self.act(BO, inc[0]["id"], "accept").get_json(), {"success": True, "friend": "ann"})
        self.assertTrue(self.are_friends())
        self.assertEqual(q("SELECT * FROM friend_sharing"), [])
        self.assertEqual(q("SELECT * FROM friend_requests"), [])
        for uid in (ANN, BO):
            f = self.client(uid).get("/friends").get_json()["friends"][0]
            self.assertFalse(f["shares_collection"] or f["shares_watchlist"])

    def test_both_asking_makes_friends_at_once(self):
        self.ask(ANN, BO)
        res = self.send(BO, "ann").get_json()
        self.assertTrue(res["friends"])
        self.assertTrue(self.are_friends())
        self.assertEqual(q("SELECT * FROM friend_requests"), [])

    def test_not_allowed(self):
        self.assertEqual(self.send(ANN, "nobody").get_json(), {"error": UNKNOWN})
        self.assertEqual(self.send(ANN, "b" * 300).get_json(), {"error": UNKNOWN})
        self.assertEqual(self.send(ANN, "bo@x.com").get_json(), {"error": UNKNOWN})     # never by email
        self.assertIn("your own", self.send(ANN, "Ann").get_json()["error"])
        self.assertEqual(self.client(ANN).post("/friend-requests", json={"username": 5}).status_code, 400)
        self.assertEqual(self.client(ANN).post("/friend-requests", json=["bo"]).status_code, 400)
        self.ask()
        self.assertEqual(self.send(ANN, "bo").get_json(), {"error": "You already sent bo a request."})
        q("DELETE FROM friend_requests")
        q("INSERT INTO friendships (user_low, user_high, created_at) VALUES (1, 2, NOW())")
        self.assertIn("already friends", self.send(ANN, "bo").get_json()["error"])

    def test_no_thanks_is_not_told_and_blocks_asking_for_30_days(self):
        rid = self.ask()
        before = self.page(ANN)["outgoing"]
        self.assertEqual(self.act(BO, rid, "decline").status_code, 200)
        self.assertEqual(self.page(BO)["incoming"], [])
        self.assertEqual(self.page(ANN)["outgoing"], before)          # looks exactly as before
        self.assertEqual(self.send(ANN, "bo").get_json(), {"error": "You already sent bo a request."})
        # cancel and send again within 30 days: the same words as a normal send, and nothing arrives
        self.assertEqual(self.act(ANN, rid, "cancel").status_code, 200)
        self.assertEqual(self.send(ANN, "bo").get_json(), {"success": True, "friends": False, "message": "Request sent to bo."})
        self.assertEqual([r["username"] for r in self.page(ANN)["outgoing"]], ["bo"])
        self.assertEqual(self.page(BO)["incoming"], [])
        self.age(31)
        self.age(31, "declined_at")
        self.assertEqual(self.page(ANN)["outgoing"], [])              # dropped off
        self.ask()                                                    # and can ask again for real

    def test_an_unanswered_request_drops_off_after_30_days(self):
        rid = self.ask()
        self.age(31)
        self.assertEqual((self.page(ANN)["outgoing"], self.page(BO)["incoming"]), ([], []))
        self.assertEqual(self.act(BO, rid, "accept").status_code, 404)
        self.assertEqual(self.act(ANN, rid, "cancel").status_code, 404)
        self.assertFalse(self.send(BO, "ann").get_json()["friends"])  # an old request doesn't make friends

    def test_block_and_unblock(self):
        rid = self.ask()
        self.assertEqual(self.act(BO, rid, "block").status_code, 200)
        self.assertEqual(self.page(BO)["blocked"], [{"id": ANN, "username": "ann"}])
        self.assertIn("You blocked ann", self.send(BO, "ann").get_json()["error"])
        self.age(31)
        self.age(31, "declined_at")
        self.assertEqual(self.send(ANN, "bo").get_json()["message"], "Request sent to bo.")    # not told
        self.assertEqual([r["username"] for r in self.page(ANN)["outgoing"]], ["bo"])
        self.assertEqual(self.page(BO)["incoming"], [])
        self.assertEqual(self.client(BO).delete(f"/friend-blocks/{ANN}").status_code, 200)
        self.assertEqual(self.page(BO)["incoming"], [])               # what was sent while blocked never appears
        self.assertEqual(self.client(BO).delete(f"/friend-blocks/{ANN}").status_code, 404)

    def test_removing_a_friend_leaves_no_old_request_behind(self):
        self.ask()
        q("INSERT INTO invite_links (owner_id, token, created_at, expires_at) VALUES (2, %s, NOW(), NOW() + INTERVAL 1 DAY)", ("a" * 32,))
        self.assertEqual(self.client(ANN).post("/invites/accept", json={"token": "a" * 32}).status_code, 200)
        self.assertEqual(q("SELECT * FROM friend_requests"), [])      # an invite link settles it too
        self.assertEqual(self.client(ANN).delete(f"/friends/{BO}").status_code, 200)
        self.assertFalse(self.are_friends())
        self.assertEqual(self.page(BO)["incoming"], [])

    def test_a_third_person_cannot_see_or_answer(self):
        rid = self.ask()
        self.assertEqual(self.page(CY), {"available": True, "incoming": [], "outgoing": [], "blocked": []})
        for what in ("accept", "decline", "block", "cancel"):
            self.assertEqual(self.act(CY, rid, what).get_json(), {"error": "That request isn't there any more."}, what)
        # and the two sides can't use each other's buttons
        self.assertEqual(self.act(ANN, rid, "accept").status_code, 404)
        self.assertEqual(self.act(BO, rid, "cancel").status_code, 404)
        self.assertFalse(self.are_friends())
        self.assertEqual(len(self.page(BO)["incoming"]), 1)

    def test_login_is_needed(self):
        anon = self.app.app.test_client()
        for method, path in (("get", "/friend-requests"), ("get", "/friend-requests/count"), ("post", "/friend-requests"),
                             ("post", "/friend-requests/1/accept"), ("delete", "/friend-blocks/1")):
            self.assertEqual(getattr(anon, method)(path).status_code, 401, path)


class SameMoment(Base):
    ROUNDS = 8

    def reset(self):
        for t in TABLES:
            q(f"DELETE FROM {t}")

    def test_two_accepts(self):
        for _ in range(self.ROUNDS):
            self.reset()
            rid = self.ask()
            other = self.app.app.test_client()
            with other.session_transaction() as s:
                s["_user_id"] = str(BO)
            a, b = self.together(lambda: self.act(BO, rid, "accept"), lambda: other.post(f"/friend-requests/{rid}/accept"))
            self.assertEqual(sorted((a.status_code, b.status_code)), [200, 404])
            self.assertEqual(len(q("SELECT id FROM friendships")), 1)

    def test_cancel_while_the_other_accepts(self):
        for _ in range(self.ROUNDS):
            self.reset()
            rid = self.ask()
            self.client(ANN)
            a, b = self.together(lambda: self.act(ANN, rid, "cancel"), lambda: self.act(BO, rid, "accept"))
            self.assertEqual(sorted((a.status_code, b.status_code)), [200, 404])
            self.assertEqual(self.are_friends(), b.status_code == 200)

    def test_both_send_at_once(self):
        for _ in range(self.ROUNDS):
            self.reset()
            self.client(ANN), self.client(BO)
            a, b = self.together(lambda: self.send(ANN, "bo"), lambda: self.send(BO, "ann"))
            self.assertEqual((a.status_code, b.status_code), (200, 200))
            self.assertTrue(self.are_friends())
            self.assertEqual(q("SELECT * FROM friend_requests"), [])


class Limits(Base):
    def test_ten_an_hour_counting_misspellings(self):
        for i in range(10):
            self.assertEqual(self.send(ANN, f"nobody{i}").status_code, 404)
        self.assertEqual(self.send(ANN, "bo").status_code, 429)
        self.assertEqual(self.page(BO)["incoming"], [])
        self.assertEqual(self.send(BO, "cy").status_code, 200)          # counted per person
        q("UPDATE friend_request_sends SET sent_at = sent_at - INTERVAL 61 MINUTE")
        self.assertEqual(self.send(ANN, "bo").status_code, 200)

    def test_thirty_a_day(self):
        for _ in range(30):
            q("INSERT INTO friend_request_sends (user_id, sent_at) VALUES (1, UTC_TIMESTAMP() - INTERVAL 2 HOUR)")
        self.assertEqual(self.send(ANN, "bo").status_code, 429)
        q("UPDATE friend_request_sends SET sent_at = sent_at - INTERVAL 23 HOUR")
        self.assertEqual(self.send(ANN, "bo").status_code, 200)

    def test_twenty_waiting_at_most(self):
        for i in range(100, 121):
            q("INSERT INTO users (id, username, email, password_hash) VALUES (%s, %s, %s, 'x')", (i, f"u{i}", f"u{i}@x.com"))
        for i in range(100, 120):
            q("INSERT INTO friend_requests (from_user, to_user, state, created_at) VALUES (1, %s, 'open', UTC_TIMESTAMP())", (i,))
        self.assertIn("20 requests waiting", self.send(ANN, "u120").get_json()["error"])
        rid = q("SELECT id FROM friend_requests WHERE to_user = 100")[0]["id"]
        self.act(ANN, rid, "cancel")
        self.assertEqual(self.send(ANN, "u120").status_code, 200)


class Account(Base):
    def test_deleting_an_account_removes_requests_and_blocks(self):
        rid = self.ask(ANN, BO)
        self.act(BO, rid, "block")
        self.ask(CY, ANN)
        self.send(ANN, "nobody")
        res = self.client(ANN).post("/delete-account", json={"confirm": "DELETE", "password": PW})
        self.assertEqual(res.status_code, 200, res.get_json())
        for t in ("friend_requests", "friend_blocks"):
            self.assertEqual(q(f"SELECT * FROM {t}"), [], t)
        self.assertEqual(q("SELECT * FROM friend_request_sends WHERE user_id = 1"), [])


class Migration(Base):
    def test_hidden_without_the_tables_and_019_runs_twice(self):
        run_file("db", "undo", "019_friend_requests_undo.sql")
        try:
            self.assertEqual(self.page(ANN), {"available": False, "incoming": [], "outgoing": [], "blocked": []})
            self.assertEqual(self.client(ANN).get("/friend-requests/count").get_json()["incoming"], 0)
            self.assertEqual(self.send(ANN, "bo").status_code, 503)
            # the old ways of becoming and stopping being friends still work
            q("INSERT INTO friendships (user_low, user_high, created_at) VALUES (1, 2, NOW())")
            self.assertEqual(self.client(ANN).delete(f"/friends/{BO}").status_code, 200)
        finally:
            run_file("db", "migrations", "019_friend_requests.sql")
            run_file("db", "migrations", "019_friend_requests.sql")
        self.ask()


class Usernames(Base):
    def signup(self, username, email):
        return self.app.app.test_client().post("/signup", json={"username": username, "email": email, "password": PW})

    def test_case_and_outside_spaces_are_the_same_name(self):
        self.assertEqual(self.signup("2xxbc", "a@t.com").status_code, 200)
        for i, again in enumerate(("2XXBC", "  2xxbc  ", "2xxbc")):
            res = self.signup(again, f"b{i}@t.com")
            self.assertEqual(res.get_json(), {"error": "Username or email already in use"}, repr(again))

    def test_two_signups_at_the_same_moment(self):
        for n in range(6):
            a, b = self.together(lambda: self.signup(f"twin{n}", f"l{n}@t.com"), lambda: self.signup(f"TWIN{n}", f"r{n}@t.com"))
            self.assertEqual(sorted((a.status_code, b.status_code)), [200, 400])
        self.assertEqual(len(q("SELECT id FROM users WHERE username LIKE 'twin%'")), 6)

    def test_new_names_use_plain_characters_only(self):
        self.assertEqual(self.signup("A.b-c_9", "ok@t.com").status_code, 200)
        for i, bad in enumerate(("two words", "zero\u200bwidth", "\u0430nn2", "jos\u00e9", "semi;colon", "new\nline")):
            res = self.signup(bad, f"bad{i}@t.com")
            self.assertEqual(res.status_code, 400, repr(bad))
            self.assertIn("letters a to z", res.get_json()["error"])

    def test_older_names_still_log_in_and_are_found(self):
        h = bcrypt.hashpw(PW.encode(), bcrypt.gensalt(4)).decode()
        q("INSERT INTO users (id, username, email, password_hash) VALUES (50, 'Ren\u00e9 the 2nd!', 'r@t.com', %s)", (h,))
        res = self.app.app.test_client().post("/login", json={"username": "rene the 2nd!", "password": PW})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.send(ANN, "Ren\u00e9 the 2nd!").status_code, 200)


if __name__ == "__main__":
    unittest.main()
