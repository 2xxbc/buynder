"""Trade offers between friends on a real (throwaway) MySQL: two-way, each one-way, cash (flipped for the friend), decline, cancel, a card that is gone,
two accepts at the same time, a card in two open offers, not friends, a stranger's id, a quantity above one, a private collection (typed card, the friend picks
the copy), unfriend and delete-account close open offers, the receiver's price paid is the agreed value (never the giver's), their own products row off the
watchlist, and the whole feature stays quiet before migration 014 has run."""
import os
import re
import sys
import threading
import unittest
from datetime import datetime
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


def migration_statements():
    with open(os.path.join(ROOT, "db", "migrations", "014_trade_offers.sql")) as f:
        sql = f.read()
    sql = "\n".join(re.sub(r"--.*$", "", line) for line in sql.splitlines())
    return [s.strip() for s in sql.split(";") if s.strip()]


def setUpModule():
    global CFG
    try:
        CFG = DB.start()
    except Exception:
        DB.stop()
        raise
    if CFG is None:
        return
    realschema.load(CFG, upto=14)           # the REAL tables: db/schema.sql plus migrations 001 to 014 (015 is applied inside the tests that need it)


def make_users():
    """The four people (ids 1-4); put back before every test because delete-account removes one."""
    h = bcrypt.hashpw(PW.encode(), bcrypt.gensalt(4)).decode()
    for i, n in ((1, "ann"), (2, "bo"), (3, "cy"), (4, "di")):
        q("INSERT IGNORE INTO users (id, username, email, password_hash) VALUES (%s, %s, %s, %s)", (i, n, f"{n[0]}@x.com", h))


def tearDownModule():
    DB.stop()


def q(sql, args=()):
    c = mysql.connector.connect(**CFG)
    cur = c.cursor(dictionary=True)
    cur.execute(sql, args)
    rows = cur.fetchall() if cur.description else []
    c.commit()
    c.close()
    return rows


ANN, BO, CY, DI = 1, 2, 3, 4


class FriendTradesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        if CFG is None:
            self.skipTest("mysqld is not installed")
        for t in ("trade_offer_items", "trade_offers", "trade_items", "trades", "collection", "price_history", "products", "friendships", "friend_sharing", "market_cards"):
            q(f"DELETE FROM {t}")
        make_users()
        self.app._PAID_NULLABLE = False
        self.app.db_config = CFG
        import friend_trades
        import friends
        friend_trades.ctx["db_config"] = CFG
        friends.ctx["db_config"] = CFG
        import shares
        shares.ctx["db_config"] = CFG
        users = {i: self.app.User(i, n, f"{n}@x.com") for i, n in ((1, "ann"), (2, "bo"), (3, "cy"), (4, "di"))}
        p = mock.patch.object(self.app, "load_user", side_effect=lambda uid: users.get(int(uid)))
        p.start()
        self.addCleanup(p.stop)
        self.clients = {}
        self.befriend(ANN, BO)
        self.cards = {}

    def client(self, uid):
        if uid not in self.clients:
            c = self.app.app.test_client()
            with c.session_transaction() as s:
                s["_user_id"] = str(uid)
                s["_fresh"] = True
            self.clients[uid] = c
        return self.clients[uid]

    def befriend(self, a, b):
        lo, hi = sorted((a, b))
        q("INSERT INTO friendships (user_low, user_high, created_at) VALUES (%s,%s,NOW())", (lo, hi))

    def share(self, uid, on=True):
        q("INSERT INTO friend_sharing (user_id, share_collection) VALUES (%s,%s) ON DUPLICATE KEY UPDATE share_collection = VALUES(share_collection)", (uid, int(on)))

    def product(self, uid, name, ptid, watch=1):
        q("INSERT INTO products (user_id, on_watchlist, name, set_name, poketrace_id, image_url) VALUES (%s,%s,%s,'Set',%s,'u.png')", (uid, watch, name, ptid))
        return q("SELECT MAX(id) AS i FROM products")[0]["i"]

    def own(self, uid, name, ptid, qty=1, paid=None, cond="NEAR_MINT"):
        pid = self.product(uid, name, ptid)
        q("INSERT INTO collection (user_id, product_id, quantity, price_paid, card_condition) VALUES (%s,%s,%s,%s,%s)", (uid, pid, qty, paid, cond))
        return q("SELECT MAX(id) AS i FROM collection")[0]["i"], pid

    def offer(self, frm, to, give, want, **extra):
        return self.client(frm).post("/trade-offers", json={"to_user": to, "give": give, "want": want, **extra})

    def send(self, frm, to, give, want, **extra):
        r = self.offer(frm, to, give, want, **extra)
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["offer_id"]

    def accept(self, uid, oid, **body):
        return self.client(uid).post(f"/trade-offers/{oid}/accept", json=body)

    def coll(self, uid):
        return q("SELECT c.*, p.name, p.poketrace_id, p.on_watchlist, p.user_id AS puser FROM collection c JOIN products p ON p.id = c.product_id WHERE c.user_id = %s ORDER BY c.id", (uid,))

    # ------------------------------------------------------------ the day written into both histories
    def trade_pair(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b")
        return self.send(ANN, BO, [{"collection_id": a}], [{"collection_id": b}])

    def accept_at(self, body, now=datetime(2026, 12, 28, 4, 45, 0)):
        """Accept while the server clock says `now` (UTC): 04:45 on Dec 28 is 11:45 PM on Dec 27 in New York."""
        import friend_trades
        oid = self.trade_pair()
        with mock.patch.object(friend_trades, "utcnow", return_value=now):
            r = self.accept(BO, oid, **body)
        self.assertEqual(r.status_code, 200, r.get_json())
        return [str(x["trade_date"]) for x in q("SELECT trade_date FROM trades ORDER BY user_id")]

    def test_the_accepting_persons_own_day_is_written_for_both_without_the_new_column(self):
        self.assertEqual(self.accept_at({"local_day": "2026-12-27"}), ["2026-12-27", "2026-12-27"])
        self.assertIsNone(self.client(ANN).get("/trades").get_json()["trades"][0]["accepted_at"])        # no column: the page uses the date as before

    def test_no_day_sent_means_the_utc_day(self):
        self.assertEqual(self.accept_at({}), ["2026-12-28", "2026-12-28"])

    def test_a_day_a_zone_ahead_of_utc_is_taken_too(self):
        self.assertEqual(self.accept_at({"local_day": "2026-12-29"}, datetime(2026, 12, 28, 20, 30, 0)), ["2026-12-29", "2026-12-29"])     # Tokyo, 5:30 AM on the 29th

    def test_a_bad_or_far_off_day_falls_back_to_the_utc_day(self):
        for bad in ("2026-12-30", "2026-12-26", "2026-02-30", "nonsense", "2026-1-5", 20261227, None, ["2026-12-27"], "2026-12-27 "):
            q("DELETE FROM trade_items")
            q("DELETE FROM trades")
            q("DELETE FROM trade_offer_items")
            q("DELETE FROM trade_offers")
            q("DELETE FROM collection")
            q("DELETE FROM products")
            self.assertEqual(self.accept_at({"local_day": bad}), ["2026-12-28", "2026-12-28"], repr(bad))

    def test_with_the_new_column_the_exact_moment_is_stored_for_both_and_typed_dates_never_move(self):
        import timeutil
        for st in realschema.statements(os.path.join(ROOT, "db", "migrations", "015_trades_accepted_at.sql")):
            q(st)                                                                    # the real migration file, not a hand-typed ALTER
        timeutil._HAS.clear()
        self.addCleanup(lambda: (q("ALTER TABLE trades DROP COLUMN accepted_at"), timeutil._HAS.clear()))
        q("INSERT INTO trades (user_id, trade_date, cash_amount, cash_direction, notes) VALUES (%s, '2026-12-27', 0, 'none', 'typed by hand')", (BO,))
        self.assertEqual(self.accept_at({"local_day": "2026-12-27"}), ["2026-12-27", "2026-12-27", "2026-12-27"])
        rows = q("SELECT user_id, accepted_at, notes FROM trades ORDER BY id")
        self.assertIsNone(rows[0]["accepted_at"])                                      # the hand-logged trade has no moment: it keeps the date typed
        self.assertEqual([str(r["accepted_at"]) for r in rows[1:]], ["2026-12-28 04:45:00"] * 2)
        for uid in (ANN, BO):
            got = {t["notes"]: t for t in self.client(uid).get("/trades").get_json()["trades"]}
            moments = [t["accepted_at"] for t in got.values() if t["accepted_at"]]
            self.assertEqual(moments, ["2026-12-28T04:45:00Z"])                       # marked UTC: each browser shows its own day
            typed = [t for t in got.values() if t["notes"] == "typed by hand"]
            if typed:
                self.assertIsNone(typed[0]["accepted_at"])
                self.assertEqual(typed[0]["trade_date"], "2026-12-27")

    # ------------------------------------------------------------ a hand-typed trade date never moves (real tables: db/schema.sql has a trades.created_at on EVERY row)
    def typed_trade(self, uid, day="2026-03-15"):
        """A trade the person logged by hand. The real table fills created_at (NOW) on every row, so this row's created_at is today, not the typed day."""
        q("INSERT INTO trades (user_id, trade_date, cash_amount, cash_direction, notes) VALUES (%s, %s, 0, 'none', 'by hand')", (uid, day))

    def shared_trade_days(self, owner):
        import secrets
        token = secrets.token_urlsafe(32)
        q("INSERT INTO share_links (token, owner_id, include_collection, include_watchlist, include_trades) VALUES (%s, %s, 0, 0, 1)", (token, owner))
        return [(t["trade_date"], t.get("accepted_at")) for t in self.client(BO if owner == ANN else ANN).get(f"/shared/{token}").get_json()["trades"]]

    def check_typed_date_stays(self):
        self.typed_trade(ANN)
        mine = self.client(ANN).get("/trades").get_json()["trades"]
        self.assertEqual([(t["trade_date"], t["accepted_at"]) for t in mine], [("2026-03-15", None)])     # the date typed, and no moment: the page shows March 15
        self.assertNotIn("created_at", mine[0])                                                                # the row-written moment is never sent for the day
        self.assertEqual(self.shared_trade_days(ANN), [("2026-03-15", None)])                                  # the same in a shared view

    def test_a_hand_typed_trade_date_stays_before_database_change_015(self):
        self.check_typed_date_stays()

    def test_a_hand_typed_trade_date_stays_after_database_change_015(self):
        import timeutil
        for st in realschema.statements(os.path.join(ROOT, "db", "migrations", "015_trades_accepted_at.sql")):
            q(st)
        timeutil._HAS.clear()
        self.addCleanup(lambda: (q("ALTER TABLE trades DROP COLUMN accepted_at"), timeutil._HAS.clear()))
        self.check_typed_date_stays()

    def test_the_new_column_name_exists_nowhere_yet(self):
        """Database change 015 must add a column that is not already in db/schema.sql or migrations 008 to 014 (a clash fails on the real database)."""
        self.assertEqual(q("SELECT COUNT(*) AS n FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'trades' AND COLUMN_NAME = 'accepted_at'")[0]["n"], 0)
        import timeutil
        for st in realschema.statements(os.path.join(ROOT, "db", "migrations", "015_trades_accepted_at.sql")):
            q(st)                                          # runs cleanly on the real tables (no "Duplicate column name")
        timeutil._HAS.clear()
        q("ALTER TABLE trades DROP COLUMN accepted_at")

    # ------------------------------------------------------------ nothing moves until accepted
    def test_sending_moves_nothing(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b")
        self.send(ANN, BO, [{"collection_id": a}], [{"collection_id": b}])
        self.assertEqual([r["name"] for r in self.coll(ANN)], ["Aaa"])
        self.assertEqual([r["name"] for r in self.coll(BO)], ["Bbb"])
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)
        self.assertEqual(self.client(BO).get("/trade-offers/count").get_json()["incoming_open"], 1)
        self.assertEqual(self.client(ANN).get("/trade-offers/count").get_json()["incoming_open"], 0)

    def test_two_way_trade_moves_both_ways_and_writes_both_histories(self):
        a, _ = self.own(ANN, "Aaa", "pt-a", paid=1.5, cond="LIGHTLY_PLAYED")
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b", paid=7.0, cond="MODERATELY_PLAYED")
        oid = self.send(ANN, BO, [{"collection_id": a, "agreed_value": 10}], [{"collection_id": b, "agreed_value": 12}], cash_amount=2, cash_direction="paid", notes="hi")
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 200, r.get_json())
        ann, bo = self.coll(ANN), self.coll(BO)
        self.assertEqual([(x["name"], x["card_condition"]) for x in ann], [("Bbb", "MODERATELY_PLAYED")])      # condition travels with the card
        self.assertEqual([(x["name"], x["card_condition"]) for x in bo], [("Aaa", "LIGHTLY_PLAYED")])
        self.assertEqual(float(ann[0]["price_paid"]), 12.0)                                                  # the AGREED value, never the giver's own price paid (7.0)
        self.assertEqual(float(bo[0]["price_paid"]), 10.0)                                                   # (1.5 was Ann's)
        self.assertEqual((ann[0]["puser"], ann[0]["on_watchlist"]), (ANN, 0))                                # her OWN products row, off her watchlist
        self.assertEqual((bo[0]["puser"], bo[0]["on_watchlist"]), (BO, 0))
        t_ann = q("SELECT * FROM trades WHERE user_id = %s", (ANN,))[0]
        t_bo = q("SELECT * FROM trades WHERE user_id = %s", (BO,))[0]
        self.assertEqual((t_ann["cash_direction"], t_bo["cash_direction"], float(t_ann["cash_amount"]), t_ann["notes"]), ("paid", "received", 2.0, "hi"))   # flipped for the friend
        gi = lambda t, s: [x["card_name"] for x in q("SELECT * FROM trade_items WHERE trade_id = %s AND side = %s", (t["id"], s))]    # noqa: E731
        self.assertEqual((gi(t_ann, "gave"), gi(t_ann, "got"), gi(t_bo, "gave"), gi(t_bo, "got")), (["Aaa"], ["Bbb"], ["Bbb"], ["Aaa"]))
        self.assertEqual(q("SELECT status FROM trade_offers")[0]["status"], "accepted")

    def test_one_way_gift_from_the_sender(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        oid = self.send(ANN, BO, [{"collection_id": a}], [])
        self.assertEqual(self.accept(BO, oid).status_code, 200)
        self.assertEqual(self.coll(ANN), [])
        self.assertEqual([x["name"] for x in self.coll(BO)], ["Aaa"])
        self.assertIsNone(self.coll(BO)[0]["price_paid"])                    # no agreed value: unknown, not the giver's price

    def test_one_way_the_sender_asks_for_a_card_and_gives_cash(self):
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b")
        oid = self.send(ANN, BO, [], [{"collection_id": b, "agreed_value": 9}], cash_amount=9, cash_direction="paid")
        self.assertEqual(self.accept(BO, oid).status_code, 200)
        self.assertEqual([x["name"] for x in self.coll(ANN)], ["Bbb"])
        self.assertEqual(self.coll(BO), [])
        self.assertEqual(q("SELECT cash_direction FROM trades WHERE user_id = %s", (BO,))[0]["cash_direction"], "received")

    def test_an_offer_with_no_cards_is_refused(self):
        self.assertEqual(self.offer(ANN, BO, [], [], cash_amount=5, cash_direction="paid").status_code, 400)

    # ------------------------------------------------------------ answering
    def test_decline_and_cancel_move_nothing_and_close_the_offer(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        o1 = self.send(ANN, BO, [{"collection_id": a}], [])
        o2 = self.send(ANN, BO, [{"collection_id": a}], [])
        self.assertEqual(self.client(BO).post(f"/trade-offers/{o1}/decline").status_code, 200)
        self.assertEqual(self.client(ANN).post(f"/trade-offers/{o2}/cancel").status_code, 200)
        self.assertEqual([r["status"] for r in q("SELECT status FROM trade_offers ORDER BY id")], ["declined", "cancelled"])
        self.assertEqual(self.accept(BO, o1).status_code, 409)               # a closed offer cannot be accepted
        self.assertEqual(len(self.coll(ANN)), 1)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)

    def test_only_the_right_person_can_answer(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        oid = self.send(ANN, BO, [{"collection_id": a}], [])
        self.befriend(ANN, CY)
        for uid, path in ((ANN, "accept"), (ANN, "decline"), (BO, "cancel"), (CY, "accept"), (CY, "decline"), (CY, "cancel"), (DI, "accept")):
            self.assertEqual(self.client(uid).post(f"/trade-offers/{oid}/{path}").status_code, 404, (uid, path))
        self.assertEqual(q("SELECT status FROM trade_offers")[0]["status"], "open")
        self.assertEqual(self.client(CY).get("/trade-offers").get_json()["offers"], [])          # a stranger sees nothing of it

    # ------------------------------------------------------------ what can go wrong
    def test_a_card_that_is_gone_moves_nothing_and_names_it(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"collection_id": b}])
        q("DELETE FROM collection WHERE id = %s", (b,))                       # Bo sold it meanwhile
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 409)
        self.assertIn("Bbb", r.get_json()["error"])
        self.assertEqual([x["name"] for x in self.coll(ANN)], ["Aaa"])         # Ann's card did NOT leave
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)
        self.assertEqual(q("SELECT status FROM trade_offers")[0]["status"], "open")

    def test_a_copy_that_was_reduced_is_gone(self):
        a, _ = self.own(ANN, "Aaa", "pt-a", qty=3)
        oid = self.send(ANN, BO, [{"collection_id": a, "quantity": 3}], [])
        q("UPDATE collection SET quantity = 2 WHERE id = %s", (a,))
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.coll(BO), [])

    def test_quantity_above_one_moves_that_many(self):
        a, _ = self.own(ANN, "Aaa", "pt-a", qty=3, paid=2)
        oid = self.send(ANN, BO, [{"collection_id": a, "quantity": 2, "agreed_value": 5}], [])
        self.assertEqual(self.accept(BO, oid).status_code, 200)
        self.assertEqual([x["quantity"] for x in self.coll(ANN)], [1])
        self.assertEqual([(x["quantity"], float(x["price_paid"])) for x in self.coll(BO)], [(2, 5.0)])
        self.assertEqual(self.offer(ANN, BO, [{"collection_id": a, "quantity": 2}], []).status_code, 409)      # only 1 left now

    def test_cannot_offer_more_than_owned_or_someone_elses_copy(self):
        a, _ = self.own(ANN, "Aaa", "pt-a", qty=1)
        b, _ = self.own(BO, "Bbb", "pt-b")
        self.assertEqual(self.offer(ANN, BO, [{"collection_id": a, "quantity": 2}], []).status_code, 409)
        self.assertEqual(self.offer(ANN, BO, [{"collection_id": b}], []).status_code, 409)               # Bo's copy offered as Ann's
        self.assertEqual(self.offer(ANN, BO, [{"collection_id": a, "quantity": 0}], []).status_code, 400)

    def test_not_friends_cannot_send_and_unfriending_closes_open_offers(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.assertEqual(self.offer(ANN, CY, [{"collection_id": a}], []).status_code, 403)
        self.assertEqual(self.offer(ANN, 9999, [{"collection_id": a}], []).status_code, 403)
        oid = self.send(ANN, BO, [{"collection_id": a}], [])
        self.assertEqual(self.client(BO).delete(f"/friends/{ANN}").status_code, 200)
        self.assertEqual(q("SELECT status FROM trade_offers")[0]["status"], "closed")
        self.assertEqual(self.accept(BO, oid).status_code, 409)
        self.assertEqual(len(self.coll(ANN)), 1)

    def test_unfriended_between_send_and_accept_moves_nothing(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        oid = self.send(ANN, BO, [{"collection_id": a}], [])
        q("DELETE FROM friendships")                                           # (removed some other way)
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 409)
        self.assertEqual(self.coll(BO), [])
        self.assertEqual(q("SELECT status FROM trade_offers")[0]["status"], "closed")

    def test_two_accepts_at_the_same_time_move_the_cards_once(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        oid = self.send(ANN, BO, [{"collection_id": a}], [])
        results = []
        barrier = threading.Barrier(2)

        def go():
            c = self.app.app.test_client()
            with c.session_transaction() as s:
                s["_user_id"] = str(BO)
                s["_fresh"] = True
            barrier.wait()
            results.append(c.post(f"/trade-offers/{oid}/accept", json={}).status_code)
        ts = [threading.Thread(target=go) for _ in range(2)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(results), [200, 409])
        self.assertEqual(len(self.coll(BO)), 1)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 2)         # one record each, not four

    def test_a_card_in_two_open_offers_goes_to_the_first_accepted(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.befriend(ANN, CY)
        o1 = self.send(ANN, BO, [{"collection_id": a}], [])
        o2 = self.send(ANN, CY, [{"collection_id": a}], [])
        self.assertEqual(self.accept(CY, o2).status_code, 200)
        r = self.accept(BO, o1)
        self.assertEqual(r.status_code, 409)
        self.assertIn("Card gone", r.get_json()["error"])
        self.assertEqual((len(self.coll(CY)), len(self.coll(BO))), (1, 0))

    # ------------------------------------------------------------ privacy
    def test_a_friends_collection_that_is_not_shared_cannot_be_picked_from(self):
        b, _ = self.own(BO, "Bbb", "pt-b")
        self.assertEqual(self.offer(ANN, BO, [], [{"collection_id": b}]).status_code, 403)

    def test_private_card_is_typed_and_the_friend_picks_the_copy(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        b1, _ = self.own(BO, "Bbb", "pt-b", paid=3, cond="NEAR_MINT")
        b2, _ = self.own(BO, "Bbb", "pt-b", paid=4, cond="HEAVILY_PLAYED")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-b", "name": "Bbb", "set_name": "Set"}])
        listed = self.client(BO).get("/trade-offers").get_json()["offers"][0]
        self.assertEqual(len(listed["i_give"][0]["my_copies"]), 2)
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 409)                                   # two copies and none picked: never guess
        self.assertEqual(r.get_json()["need_pick"], ["Bbb"])
        self.assertEqual(len(self.coll(BO)), 2)
        item = q("SELECT id FROM trade_offer_items WHERE side = 'to'")[0]["id"]
        self.assertEqual(self.accept(BO, oid, picks={str(item): b2}).status_code, 200)
        self.assertEqual([x["id"] for x in self.coll(BO) if x["name"] == "Bbb"], [b1])
        self.assertEqual([(x["card_condition"]) for x in self.coll(ANN)], ["HEAVILY_PLAYED"])
        self.assertTrue(all(x["price_paid"] is None for x in self.coll(ANN)))      # Bo's 4.00 is never copied to Ann

    def test_private_card_the_friend_does_not_own_is_gone(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        q("INSERT INTO market_cards (poketrace_id, name, set_name, image_url) VALUES ('pt-nope', 'Nope', 'Set', 'https://img.example/nope.png')")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-nope", "name": "Nope"}])
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 409)
        self.assertIn("Nope", r.get_json()["error"])
        self.assertEqual(len(self.coll(ANN)), 1)

    def test_a_picked_copy_must_be_the_friends_own_and_the_same_card(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        _, _ = self.own(BO, "Bbb", "pt-b")
        other, _ = self.own(BO, "Ccc", "pt-c")
        mine = a
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-b", "name": "Bbb"}])
        item = q("SELECT id FROM trade_offer_items WHERE side = 'to'")[0]["id"]
        for bad in (other, mine, 99999):
            self.assertEqual(self.accept(BO, oid, picks={str(item): bad}).status_code, 200 if False else 409, bad)
        self.assertEqual(len(self.coll(ANN)), 1)

    # ------------------------------------------------------------ what the offer shows is what moves
    def catalog(self, ptid, name, set_name="Base", image="https://img.example/c.png"):
        q("INSERT INTO market_cards (poketrace_id, name, set_name, image_url) VALUES (%s,%s,%s,%s) ON DUPLICATE KEY UPDATE name=VALUES(name), set_name=VALUES(set_name), image_url=VALUES(image_url)", (ptid, name, set_name, image))

    def test_the_sender_cannot_rename_the_card_the_friend_gives(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        b, _ = self.own(BO, "Charizard", "pt-char")
        self.catalog("pt-char", "Charizard", "Base", "https://img.example/char.png")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-char", "name": "Basic Energy", "set_name": "Fake Set", "image_url": "https://evil.example/x.png"}])
        row = q("SELECT card_name, set_name, image_url FROM trade_offer_items WHERE side = 'to'")[0]
        self.assertEqual((row["card_name"], row["set_name"], row["image_url"]), ("Charizard", "Base", "https://img.example/char.png"))     # from OUR data
        for who in (ANN, BO):
            text = str(self.client(who).get("/trade-offers").get_json())
            self.assertNotIn("Basic Energy", text)
            self.assertNotIn("evil.example", text)
        shown = self.client(BO).get("/trade-offers").get_json()["offers"][0]["i_give"][0]
        self.assertEqual((shown["name"], shown["image_url"]), ("Charizard", "u.png"))                          # the giver sees THEIR OWN copy's picture
        seen_by_sender = self.client(ANN).get("/trade-offers").get_json()["offers"][0]["i_get"][0]
        self.assertEqual((seen_by_sender["name"], seen_by_sender["image_url"]), ("Charizard", "https://img.example/char.png"))
        self.assertEqual(self.accept(BO, oid).status_code, 200)
        self.assertEqual([x["name"] for x in self.coll(ANN)], ["Charizard"])               # what was shown is what moved

    def test_an_unknown_poketrace_id_is_refused(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        r = self.offer(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-made-up", "name": "Charizard"}])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trade_offers")[0]["n"], 0)
        self.assertEqual(self.offer(ANN, BO, [{"collection_id": a}], [{"name": "Charizard"}]).status_code, 400)

    def test_a_wrong_poketrace_id_for_the_name_moves_the_card_that_id_names_and_shows_it(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.own(BO, "Charizard", "pt-char")
        self.own(BO, "Pikachu", "pt-pika")
        self.catalog("pt-char", "Charizard")
        self.catalog("pt-pika", "Pikachu")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-char", "name": "Pikachu"}])      # says Pikachu, id is Charizard
        self.assertEqual(self.client(BO).get("/trade-offers").get_json()["offers"][0]["i_give"][0]["name"], "Charizard")
        self.assertEqual(self.accept(BO, oid).status_code, 200)
        self.assertEqual(sorted(x["name"] for x in self.coll(BO)), ["Aaa", "Pikachu"])
        self.assertEqual([x["name"] for x in self.coll(ANN)], ["Charizard"])

    def test_a_product_row_that_differs_from_the_catalog_shows_the_catalog_to_the_sender_and_the_friends_own_copy_to_the_friend(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.own(BO, "Charizard (my own label)", "pt-char")
        self.catalog("pt-char", "Charizard")
        self.send(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-char"}])
        self.assertEqual(self.client(ANN).get("/trade-offers").get_json()["offers"][0]["i_get"][0]["name"], "Charizard")
        self.assertEqual(self.client(BO).get("/trade-offers").get_json()["offers"][0]["i_give"][0]["name"], "Charizard (my own label)")

    def test_a_card_not_in_the_catalog_falls_back_to_a_row_the_server_made(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.own(BO, "Only In Products", "pt-prod")
        self.send(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-prod", "name": "Basic Energy"}])
        self.assertEqual(q("SELECT card_name FROM trade_offer_items WHERE side = 'to'")[0]["card_name"], "Only In Products")

    def test_a_copy_whose_condition_changed_after_sending_moves_nothing(self):
        a, _ = self.own(ANN, "Aaa", "pt-a", cond="NEAR_MINT")
        oid = self.send(ANN, BO, [{"collection_id": a}], [])
        q("UPDATE collection SET card_condition = 'DAMAGED' WHERE id = %s", (a,))
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 409)
        self.assertIn("changed since the offer was sent", r.get_json()["error"])
        self.assertIn("Aaa", r.get_json()["error"])
        self.assertEqual(self.coll(BO), [])
        self.assertEqual(len(self.coll(ANN)), 1)
        self.assertEqual(q("SELECT status FROM trade_offers")[0]["status"], "open")
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)

    def test_the_friends_shared_copy_changing_condition_also_stops_it(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b", cond="NEAR_MINT")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"collection_id": b}])
        q("UPDATE collection SET card_condition = 'HEAVILY_PLAYED' WHERE id = %s", (b,))
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 409)
        self.assertIn("Bbb", r.get_json()["error"])
        self.assertEqual((len(self.coll(ANN)), len(self.coll(BO))), (1, 1))
        self.assertEqual([x["name"] for x in self.coll(ANN)], ["Aaa"])

    def test_a_new_offer_after_the_change_works(self):
        a, _ = self.own(ANN, "Aaa", "pt-a", cond="NEAR_MINT")
        o1 = self.send(ANN, BO, [{"collection_id": a}], [])
        q("UPDATE collection SET card_condition = 'DAMAGED' WHERE id = %s", (a,))
        self.assertEqual(self.accept(BO, o1).status_code, 409)
        self.assertEqual(self.client(ANN).post(f"/trade-offers/{o1}/cancel").status_code, 200)
        o2 = self.send(ANN, BO, [{"collection_id": a}], [])
        self.assertEqual(self.accept(BO, o2).status_code, 200)
        self.assertEqual([x["card_condition"] for x in self.coll(BO)], ["DAMAGED"])

    def test_a_copy_the_friend_picks_shows_its_own_condition_and_needs_no_match(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        b1, _ = self.own(BO, "Bbb", "pt-b", cond="NEAR_MINT")
        self.catalog("pt-b", "Bbb")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"poketrace_id": "pt-b"}])
        self.assertIsNone(self.client(ANN).get("/trade-offers").get_json()["offers"][0]["i_get"][0]["card_condition"])      # the sender is not told a condition it does not know
        self.assertEqual(self.client(BO).get("/trade-offers").get_json()["offers"][0]["i_give"][0]["my_copies"][0]["card_condition"], "NEAR_MINT")
        self.assertEqual(self.accept(BO, oid).status_code, 200)

    def test_the_offer_never_stores_or_shows_a_price_paid(self):
        a, _ = self.own(ANN, "Aaa", "pt-a", paid=111.11)
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b", paid=222.22)
        self.send(ANN, BO, [{"collection_id": a}], [{"collection_id": b}])
        text = str(self.client(BO).get("/trade-offers").get_json()) + str(self.client(ANN).get("/trade-offers").get_json())
        self.assertNotIn("111.11", text)
        self.assertNotIn("222.22", text)
        self.assertNotIn("price_paid", text)

    def test_the_list_is_flipped_for_the_friend(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.send(ANN, BO, [{"collection_id": a}], [], cash_amount=3, cash_direction="received")
        mine = self.client(ANN).get("/trade-offers").get_json()["offers"][0]
        theirs = self.client(BO).get("/trade-offers").get_json()["offers"][0]
        self.assertEqual((mine["direction"], mine["cash_direction"], [i["name"] for i in mine["i_give"]]), ("outgoing", "received", ["Aaa"]))
        self.assertEqual((theirs["direction"], theirs["cash_direction"], [i["name"] for i in theirs["i_get"]], theirs["i_give"]), ("incoming", "paid", ["Aaa"], []))

    def test_the_friends_collection_list_gives_the_copy_ids_but_no_price_paid(self):
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b", paid=5)
        items = self.client(ANN).get(f"/friends/{BO}/collection")
        self.assertEqual(items.status_code, 200, items.get_json())
        it = items.get_json()["items"][0]
        self.assertEqual(it["collection_id"], b)
        self.assertNotIn("price_paid", it)

    # ------------------------------------------------------------ limits, deleting, before the migration
    def test_too_many_open_offers_are_refused(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        for _ in range(20):
            self.send(ANN, BO, [{"collection_id": a}], [])
        self.assertEqual(self.offer(ANN, BO, [{"collection_id": a}], []).status_code, 429)

    def test_deleting_an_account_removes_its_offers_and_moves_nothing(self):
        a, _ = self.own(ANN, "Aaa", "pt-a")
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b")
        self.send(ANN, BO, [{"collection_id": a}], [])
        self.send(BO, ANN, [{"collection_id": b}], [])
        r = self.client(BO).post("/delete-account", json={"confirm": "DELETE", "password": PW})
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trade_offers")[0]["n"], 0)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trade_offer_items")[0]["n"], 0)
        self.assertEqual([x["name"] for x in self.coll(ANN)], ["Aaa"])
        self.assertEqual(self.client(ANN).get("/trade-offers").get_json()["offers"], [])

    def test_before_the_migration_everything_is_quiet(self):
        q("DROP TABLE trade_offer_items")
        q("DROP TABLE trade_offers")
        try:
            r = self.client(ANN).get("/trade-offers")
            self.assertEqual((r.status_code, r.get_json()["available"], r.get_json()["offers"]), (200, False, []))
            self.assertEqual(self.client(ANN).get("/trade-offers/count").get_json()["incoming_open"], 0)
            self.assertEqual(self.client(ANN).post("/trade-offers", json={"to_user": BO, "give": [], "want": [{"poketrace_id": "x", "name": "x"}]}).status_code, 503)
            self.assertEqual(self.client(BO).delete(f"/friends/{ANN}").status_code, 200)      # unfriending still works
        finally:
            for st in migration_statements():
                q(st)


if __name__ == "__main__":
    unittest.main()
