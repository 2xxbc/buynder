"""shares.py (share links upgrade) with an in-memory fake database in its own tiny Flask app."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from flask import Flask
from flask_login import LoginManager, UserMixin

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import shares  # noqa: E402

now = lambda: datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: E731
NAMES = {1: "alice", 2: "bob", 3: "cara"}


class U(UserMixin):
    def __init__(self, uid):
        self.id = uid


class DB:
    def __init__(self, upgraded=True):
        self.upgraded, self.links, self.access, self.guests, self.next = upgraded, [], [], [], 1

    def link(self, token, owner=1, **kw):
        row = {"id": self.next, "token": token, "owner_id": owner, "label": None, "expires_at": None, "active": 1,
               "created_at": now(), "include_collection": 1, "include_watchlist": 0, "include_trades": 0, "show_paid": 0,
               "max_viewers": None, **kw}
        self.next += 1
        self.links.append(row)
        return row


class Cur:
    def __init__(self, db):
        self.db, self.rows, self.rowcount = db, [], 0

    def execute(self, sql, a=()):
        db, q = self.db, " ".join(sql.split())
        self.rows, self.rowcount = [], 0
        a = list(a) if isinstance(a, (list, tuple)) else [a]
        if "information_schema.columns" in q:
            self.rows = [{"n": 1 if db.upgraded else 0}]
        elif q.startswith("INSERT INTO share_links"):
            row = db.link(a[0], owner=a[1], label=a[2], expires_at=a[3])
            if db.upgraded:
                row.update(include_collection=a[4], include_watchlist=a[5], show_paid=a[6], max_viewers=a[7])
        elif q.startswith("SELECT * FROM share_links WHERE token"):
            self.rows = [l for l in db.links if l["token"] == a[0]]
        elif q.startswith("SELECT * FROM share_links WHERE owner_id"):
            self.rows = [l for l in db.links if l["owner_id"] == a[0]]
        elif q.startswith("UPDATE share_links SET active = 0"):
            for l in db.links:
                if l["id"] == a[0] and l["owner_id"] == a[1] and l["active"]:
                    l["active"], self.rowcount = 0, 1
        elif q.startswith("SELECT id FROM share_links WHERE id"):
            self.rows = [{"id": l["id"]} for l in db.links if l["id"] == a[0] and l["owner_id"] == a[1]]
        elif q.startswith("SELECT id FROM share_access"):
            self.rows = [x for x in db.access if x["share_link_id"] == a[0] and x["viewer_id"] == a[1]]
        elif q.startswith("SELECT id FROM share_guests"):
            self.rows = [x for x in db.guests if x["share_link_id"] == a[0] and x["guest_hash"] == a[1]]
        elif "(SELECT COUNT(*) FROM share_access" in q:
            self.rows = [{"n": sum(x["share_link_id"] == a[0] for x in db.access) + sum(x["share_link_id"] == a[1] for x in db.guests)}]
        elif q.startswith("INSERT INTO share_access"):
            db.access.append({"id": len(db.access) + 1, "share_link_id": a[0], "viewer_id": a[1], "first_opened": a[2], "last_opened": a[3], "views": 1})
        elif q.startswith("INSERT INTO share_guests"):
            db.guests.append({"id": len(db.guests) + 1, "share_link_id": a[0], "guest_hash": a[1], "first_opened": a[2], "last_opened": a[3], "views": 1})
        elif q.startswith("INSERT IGNORE INTO share_access"):
            if not any(x["share_link_id"] == a[0] and x["viewer_id"] == a[1] for x in db.access):
                db.access.append({"id": len(db.access) + 1, "share_link_id": a[0], "viewer_id": a[1], "first_opened": now(), "last_opened": now(), "views": 1})
        elif q.startswith("UPDATE share_access SET last_opened = %s, views"):
            next(x for x in db.access if x["id"] == a[1])["views"] += 1
        elif q.startswith("UPDATE share_guests SET last_opened = %s, views"):
            next(x for x in db.guests if x["id"] == a[1])["views"] += 1
        elif q.startswith("UPDATE share_access SET last_opened") or q.startswith("UPDATE share_guests SET last_opened"):
            pass
        elif "FROM share_access WHERE share_link_id IN" in q:
            ids = a
            self.rows = [{"id": i, "people": len(p), "views": sum(x["views"] for x in p), "first": min(x["first_opened"] for x in p),
                          "last": max(x["last_opened"] for x in p)} for i in ids
                         if (p := [x for x in db.access if x["share_link_id"] == i])]
        elif "FROM share_guests WHERE share_link_id IN" in q:
            self.rows = [{"id": i, "guests": len(g), "views": sum(x["views"] for x in g), "first": min(x["first_opened"] for x in g),
                          "last": max(x["last_opened"] for x in g)} for i in a if (g := [x for x in db.guests if x["share_link_id"] == i])]
        elif "FROM share_access sa JOIN users" in q:
            self.rows = [{"username": NAMES[x["viewer_id"]], "first_opened": x["first_opened"], "last_opened": x["last_opened"], "views": x["views"]}
                         for x in db.access if x["share_link_id"] == a[0]]
        elif "FROM share_guests WHERE share_link_id = %s" in q:
            g = [x for x in db.guests if x["share_link_id"] == a[0]]
            self.rows = [{"n": len(g), "views": sum(x["views"] for x in g), "first": g[0]["first_opened"] if g else None,
                          "last": g[0]["last_opened"] if g else None}]
        elif q.startswith("SELECT username FROM users"):
            self.rows = [{"username": NAMES[a[0]]}]
        elif "FROM collection c" in q:
            self.rows = [{"quantity": 2, "price_paid": 5.0, "card_condition": "NEAR_MINT", "name": "Infernape", "set_name": "TM",
                          "image_url": "x", "poketrace_id": "p1", "current_price": 13.0}]
        elif "FROM products p WHERE p.user_id" in q:
            self.rows = [{"name": "Pikachu", "set_name": "Base", "image_url": "y", "poketrace_id": "p2", "latest_price": 4}]
        elif q.startswith("SELECT * FROM trades"):
            self.rows = []
        else:
            raise AssertionError("fake DB doesn't know: " + q[:90])

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class Conn:
    def __init__(self, db):
        self.db = db

    def cursor(self, dictionary=False):
        return Cur(self.db)

    def commit(self): pass
    def rollback(self): pass
    def close(self): pass


class NoLimit:
    def limit(self, rule):
        return lambda fn: fn


class SharesTest(unittest.TestCase):
    def setUp(self):
        self.db = DB()
        self.patch = mock.patch.object(shares.mysql.connector, "connect", side_effect=lambda **k: Conn(self.db))
        self.patch.start()
        app = Flask(__name__)
        app.secret_key = "t"
        lm = LoginManager(app)
        lm.user_loader(lambda uid: U(int(uid)))
        lm.unauthorized_handler(lambda: ({"error": "login"}, 401))

        def value_item(row, honest):
            row["current_price"] = row.get("current_price")
            return row
        shares.init_app(app, db_config={}, limiter=NoLimit(), server_error=lambda w: "boom",
                        value_sql=lambda c, p, k: ("1 AS x", "", True), value_item=value_item,
                        paid_nullable=lambda c: True, known_paid=lambda v, n: v)
        self.app = app

    def tearDown(self):
        self.patch.stop()

    def client(self, uid=None):
        c = self.app.test_client()
        if uid:
            with c.session_transaction() as s:
                s["_user_id"], s["_fresh"] = str(uid), True
        return c

    def test_create_validation(self):
        a = self.client(1)
        for body in ({"expires": "forever"}, {"expires": "custom", "days": 0}, {"expires": "custom", "days": 400},
                     {"max_viewers": 0}, {"max_viewers": "x"}, {"include_collection": False, "include_watchlist": False}):
            self.assertEqual(a.post("/create-share", json=body).status_code, 400, body)
        r = a.post("/create-share", json={"expires": "custom", "days": 3, "max_viewers": 2, "include_watchlist": True, "show_paid": True})
        link = self.db.links[0]
        self.assertEqual((r.status_code, len(r.get_json()["token"]) >= 40, link["max_viewers"], link["include_watchlist"], link["show_paid"]),
                         (200, True, 2, 1, 1))
        self.assertAlmostEqual((link["expires_at"] - now()).total_seconds(), 3 * 86400, delta=60)

    def test_guest_can_view_and_price_paid_is_hidden_by_default(self):
        self.db.link("t" * 40, include_watchlist=1)
        body = self.client().get("/shared/" + "t" * 40).get_json()
        self.assertEqual(body["owner_name"], "alice")
        self.assertNotIn("price_paid", body["collection"][0])
        self.assertEqual(body["watchlist"][0]["name"], "Pikachu")
        self.assertEqual(len(self.db.guests), 1)

    def test_price_paid_only_when_ticked(self):
        self.db.link("p" * 40, show_paid=1)
        self.assertEqual(self.client().get("/shared/" + "p" * 40).get_json()["collection"][0]["price_paid"], 5.0)

    def test_views_counted_polls_not(self):
        self.db.link("v" * 40)
        c = self.client(2)
        c.get("/shared/" + "v" * 40)
        c.get("/shared/" + "v" * 40)
        c.get("/shared/" + "v" * 40 + "?poll=1")
        self.assertEqual((len(self.db.access), self.db.access[0]["views"]), (1, 2))

    def test_owner_viewing_own_link_is_not_a_viewer(self):
        self.db.link("o" * 40)
        self.client(1).get("/shared/" + "o" * 40)
        self.assertEqual((self.db.access, self.db.guests), ([], []))

    def test_viewer_limit(self):
        self.db.link("m" * 40, max_viewers=2)
        self.assertEqual(self.client(2).get("/shared/" + "m" * 40).status_code, 200)
        self.assertEqual(self.client().get("/shared/" + "m" * 40).status_code, 200)
        self.assertEqual(self.client(3).get("/shared/" + "m" * 40).status_code, 403)        # third different person
        self.assertEqual(self.client(2).get("/shared/" + "m" * 40).status_code, 200)        # existing viewers still in
        self.assertEqual(len(self.db.access) + len(self.db.guests), 2)

    def test_inactive_links_all_look_the_same(self):
        self.db.link("r" * 40, active=0)
        self.db.link("e" * 40, expires_at=now() - timedelta(minutes=1))
        answers = {self.client().get(f"/shared/{t * 40}").get_data() for t in "re"} | {self.client().get("/shared/" + "z" * 40).get_data()}
        self.assertEqual(len(answers), 1)
        r = self.client().get("/shared/" + "r" * 40)
        self.assertEqual((r.status_code, r.get_json()["inactive"]), (404, True))

    def test_my_shares_and_viewers_for_owner_only(self):
        link = self.db.link("s" * 40)
        self.client(2).get("/shared/" + "s" * 40)
        self.client().get("/shared/" + "s" * 40)
        shares_list = self.client(1).get("/my-shares").get_json()["shares"]
        self.assertEqual((shares_list[0]["viewers"], shares_list[0]["people"], shares_list[0]["guests"], shares_list[0]["views"]), (2, 1, 1, 2))
        v = self.client(1).get(f"/share-viewers/{link['id']}").get_json()
        self.assertEqual(([x["username"] for x in v["viewers"]], v["guests"]["count"]), (["bob"], 1))
        self.assertEqual(self.client(2).get(f"/share-viewers/{link['id']}").status_code, 404)

    def test_revoke_makes_it_inactive(self):
        link = self.db.link("k" * 40)
        self.assertEqual(self.client(2).post(f"/revoke-share/{link['id']}").status_code, 404)
        self.assertEqual(self.client(1).post(f"/revoke-share/{link['id']}").status_code, 200)
        self.assertTrue(self.client().get("/shared/" + "k" * 40).get_json()["inactive"])

    def test_before_the_migration_nothing_breaks(self):
        self.db.upgraded = False
        self.db.link("l" * 40)
        self.assertEqual(self.client().get("/shared/" + "l" * 40).status_code, 401)           # login needed, as before
        body = self.client(2).get("/shared/" + "l" * 40).get_json()
        self.assertEqual(body["owner_name"], "alice")
        self.assertEqual(self.client(1).post("/create-share", json={"expires": "7d"}).status_code, 200)
        self.assertEqual(len(self.client(1).get("/my-shares").get_json()["shares"]), 2)


if __name__ == "__main__":
    unittest.main()
