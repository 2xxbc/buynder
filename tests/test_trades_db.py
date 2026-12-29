"""/log-trade and /delete-trade on a real (throwaway) MySQL: one copy, several copies (the owner picks), a blank agreed value (stays unknown, a typed 0 stays 0),
a card the person does not own, another user's copy refused, cash both ways, delete leaves the collection alone."""
import os
import sys
import unittest
from unittest import mock

import mysql.connector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
from tempdb import TempDb  # noqa: E402
import realschema  # noqa: E402

DB = TempDb()
CFG = None


def setUpModule():
    global CFG
    try:
        CFG = DB.start()
    except Exception:
        DB.stop()
        raise
    if CFG is None:
        return
    realschema.load(CFG)                    # the REAL tables: db/schema.sql plus every migration (not hand-typed ones)
    c = mysql.connector.connect(**CFG)
    cur = c.cursor()
    cur.execute("INSERT INTO users (username, email, password_hash) VALUES ('me', 'me@example.com', 'x'), ('other', 'o@example.com', 'x')")
    cur.executemany("INSERT INTO products (name) VALUES (%s)", [("Gave Card",), ("Got Card",), ("Other Card",)])
    c.commit()
    c.close()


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


class TradesDbTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        if CFG is None:
            self.skipTest("mysqld is not installed")
        for t in ("trade_items", "trades", "collection", "price_history"):
            q(f"DELETE FROM {t}")
        # products have an owner (the real table has products.user_id; this older fixture table gets the column here, so the setup lines above stay as they were)
        if not q("SELECT 1 FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'products' AND column_name = 'user_id'"):
            q("ALTER TABLE products ADD COLUMN user_id INT DEFAULT NULL")
        q("UPDATE products SET user_id = NULL")
        q("UPDATE products SET user_id = 1 WHERE name IN ('Gave Card', 'Got Card')")     # 'Other Card' stays an old row with no owner
        self.app._PAID_NULLABLE = False
        self.app.db_config = CFG
        self.client = self.app.app.test_client()
        user = self.app.User(1, "me", "me@example.com")
        self.patch = mock.patch.object(self.app, "load_user", return_value=user)
        self.patch.start()
        self.addCleanup(self.patch.stop)
        with self.client.session_transaction() as s:
            s["_user_id"] = "1"
            s["_fresh"] = True

    GAVE, GOT = 1, 2

    def trade(self, gave, got, **extra):
        return self.client.post("/log-trade", json={"trade_date": "2026-12-26", "gave": gave, "got": got, **extra})

    def own(self, user, product, qty=1, paid=None, cond="NEAR_MINT", added="2026-01-01 00:00:00"):
        q("INSERT INTO collection (user_id, product_id, quantity, price_paid, card_condition, date_added) VALUES (%s,%s,%s,%s,%s,%s)", (user, product, qty, paid, cond, added))
        return q("SELECT MAX(id) AS i FROM collection")[0]["i"]

    def rows(self, user=1):
        return q("SELECT * FROM collection WHERE user_id = %s ORDER BY id", (user,))

    OTHER = 3        # an old product row with no owner

    def test_ownerless_product_in_my_collection_can_be_traded_away(self):
        self.own(1, self.OTHER)
        r = self.trade([{"product_id": self.OTHER, "name": "Other Card"}], [])
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual([x for x in self.rows() if x["product_id"] == self.OTHER], [])

    def test_ownerless_product_that_is_not_mine_is_refused(self):
        self.own(2, self.OTHER)                              # it is in someone else's collection, not mine
        r = self.trade([], [{"product_id": self.OTHER, "name": "Other Card"}])
        self.assertEqual(r.status_code, 400, r.get_json())
        self.assertEqual(q("SELECT COUNT(*) n FROM trades")[0]["n"], 0)
        self.assertEqual(self.rows(), [])

    def test_false_date_huge_cash_and_long_notes_get_a_plain_400(self):
        card = [{"product_id": self.GAVE, "name": "Gave Card"}]
        self.own(1, self.GAVE)
        for extra in ({"trade_date": "nope"}, {"trade_date": "2026-02-30"}, {"trade_date": "0000-00-00"}, {"trade_date": 5},
                      {"cash_amount": 1e12, "cash_direction": "paid"}, {"notes": "x" * 70000}):
            r = self.trade(card, [], **extra)
            self.assertEqual(r.status_code, 400, (extra if len(str(extra)) < 80 else "long", r.get_json()))
        self.assertEqual(q("SELECT COUNT(*) n FROM trades")[0]["n"], 0)
        self.assertEqual(len(self.rows()), 1, "nothing left the collection")
        self.assertEqual(self.trade(card, [], notes="x" * 2000, trade_date="2026-12-01").status_code, 200)

    def test_one_copy_leaves_the_collection(self):
        self.own(1, self.GAVE)
        r = self.trade([{"product_id": self.GAVE, "name": "Gave Card", "agreed_value": 5}], [{"product_id": self.GOT, "name": "Got Card", "agreed_value": 4}])
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual([x["product_id"] for x in self.rows()], [self.GOT])
        self.assertEqual(float(self.rows()[0]["price_paid"]), 4.0)

    def test_several_copies_the_owner_picks_which_one_goes(self):
        old = self.own(1, self.GAVE, paid=1, added="2025-01-01 00:00:00")
        new = self.own(1, self.GAVE, paid=9, cond="LIGHTLY_PLAYED", added="2026-06-01 00:00:00")
        r = self.trade([{"product_id": self.GAVE, "name": "Gave Card", "agreed_value": 5, "collection_id": new}], [{"product_id": self.GOT, "name": "Got Card", "agreed_value": 4}])
        self.assertEqual(r.status_code, 200, r.get_json())
        left = [x["id"] for x in self.rows() if x["product_id"] == self.GAVE]
        self.assertEqual(left, [old])                                  # the NEWER copy went, not the oldest

    def test_several_copies_and_none_picked_is_refused_and_nothing_changes(self):
        self.own(1, self.GAVE)
        self.own(1, self.GAVE)
        r = self.trade([{"product_id": self.GAVE, "name": "Gave Card", "agreed_value": 5}], [{"product_id": self.GOT, "name": "Got Card", "agreed_value": 4}])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)       # not even the trade record

    def test_a_quantity_of_two_goes_down_by_one(self):
        cid = self.own(1, self.GAVE, qty=2)
        self.trade([{"product_id": self.GAVE, "name": "G", "collection_id": cid}], [{"product_id": self.GOT, "name": "Got Card"}])
        self.assertEqual([x["quantity"] for x in self.rows() if x["product_id"] == self.GAVE], [1])

    def test_a_copy_that_is_not_theirs_is_refused(self):
        theirs = self.own(2, self.GAVE)
        mine = self.own(1, self.GAVE)
        r = self.trade([{"product_id": self.GAVE, "name": "G", "collection_id": theirs}], [{"product_id": self.GOT, "name": "Got Card"}])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self.rows(2)), 1)                         # the other person's card is untouched
        self.assertEqual([x["id"] for x in self.rows()], [mine])
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)

    def test_a_copy_of_another_card_is_refused(self):
        wrong = self.own(1, 3)
        r = self.trade([{"product_id": self.GAVE, "name": "G", "collection_id": wrong}], [{"product_id": self.GOT, "name": "Got Card"}])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(len(self.rows()), 1)

    def test_a_card_they_do_not_own_removes_nothing_and_says_so(self):
        mine = self.own(1, 3)
        r = self.trade([{"product_id": self.GAVE, "name": "Gave Card", "agreed_value": 5}], [{"product_id": self.GOT, "name": "Got Card"}])
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["not_removed"], ["Gave Card"])
        self.assertIn(mine, [x["id"] for x in self.rows()])

    def test_blank_value_stays_unknown_and_a_typed_zero_stays_zero(self):
        self.own(1, self.GAVE)
        r = self.trade([{"product_id": self.GAVE, "name": "G", "agreed_value": ""}], [{"product_id": self.GOT, "name": "Got Card", "agreed_value": None}])
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertIsNone(q("SELECT agreed_value FROM trade_items WHERE side='got'")[0]["agreed_value"])
        self.assertIsNone(q("SELECT agreed_value FROM trade_items WHERE side='gave'")[0]["agreed_value"])
        self.assertIsNone(self.rows()[0]["price_paid"])                # the received card's price paid is unknown, not 0
        q("DELETE FROM collection")
        self.own(1, self.GAVE)
        self.trade([{"product_id": self.GAVE, "name": "G", "agreed_value": 0}], [{"product_id": self.GOT, "name": "Got Card", "agreed_value": 0}])
        self.assertEqual(float(q("SELECT agreed_value FROM trade_items WHERE side='got' ORDER BY id DESC LIMIT 1")[0]["agreed_value"]), 0.0)
        self.assertEqual(float(self.rows()[0]["price_paid"]), 0.0)

    def test_blank_value_on_a_table_that_cannot_hold_null_falls_back_to_zero_like_add_to_collection(self):
        self.own(1, self.GAVE)
        with mock.patch.object(self.app, "paid_nullable", return_value=False):
            self.trade([{"product_id": self.GAVE, "name": "G"}], [{"product_id": self.GOT, "name": "Got Card"}])
        self.assertEqual(float(self.rows()[0]["price_paid"]), 0.0)

    def test_nonsense_values_are_refused(self):
        self.own(1, self.GAVE)
        for bad in ("abc", "-5", "nan", "inf"):
            r = self.trade([{"product_id": self.GAVE, "name": "G", "agreed_value": bad}], [{"product_id": self.GOT, "name": "Got Card"}])
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(len(self.rows()), 1)

    def test_cash_both_ways_is_saved(self):
        self.own(1, self.GAVE)
        self.own(1, self.GAVE, qty=1, added="2026-02-02 00:00:00")
        for direction, amount in (("paid", 12.5), ("received", 7)):
            cid = self.rows()[0]["id"]
            r = self.trade([{"product_id": self.GAVE, "name": "G", "collection_id": cid}], [{"product_id": self.GOT, "name": "Got Card"}], cash_direction=direction, cash_amount=amount)
            self.assertEqual(r.status_code, 200, r.get_json())
            last = q("SELECT * FROM trades ORDER BY id DESC LIMIT 1")[0]
            self.assertEqual((last["cash_direction"], float(last["cash_amount"])), (direction, float(amount)))

    def test_deleting_a_trade_leaves_the_collection_alone(self):
        self.own(1, self.GAVE)
        self.trade([{"product_id": self.GAVE, "name": "G"}], [{"product_id": self.GOT, "name": "Got Card"}])
        before = self.rows()
        tid = q("SELECT id FROM trades")[0]["id"]
        self.assertEqual(self.client.delete(f"/delete-trade/{tid}").status_code, 200)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)
        self.assertEqual(self.rows(), before)

    def test_another_users_trade_can_not_be_deleted(self):
        q("INSERT INTO trades (user_id, trade_date) VALUES (2, '2026-12-01')")
        tid = q("SELECT id FROM trades")[0]["id"]
        self.client.delete(f"/delete-trade/{tid}")
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 1)

    def test_no_cards_at_all_is_refused(self):
        self.assertEqual(self.trade([], []).status_code, 400)
        self.assertEqual(self.trade([], [], cash_amount=5, cash_direction="received").status_code, 400)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)

    def test_a_gift_received_adds_the_card_and_logs_it(self):
        r = self.trade([], [{"product_id": self.GOT, "name": "Got Card", "agreed_value": 4}])
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual([x["product_id"] for x in self.rows()], [self.GOT])
        self.assertEqual(float(self.rows()[0]["price_paid"]), 4.0)
        self.assertEqual(q("SELECT side FROM trade_items")[0]["side"], "got")

    def test_a_gift_received_with_no_value_stays_unknown(self):
        r = self.trade([], [{"product_id": self.GOT, "name": "Got Card"}])
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(len(self.rows()), 1)

    def test_a_card_given_away_for_nothing_leaves_the_collection(self):
        self.own(1, self.GAVE)
        r = self.trade([{"product_id": self.GAVE, "name": "Gave Card"}], [])
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.rows(), [])

    def test_a_card_sold_for_cash_leaves_and_keeps_the_cash(self):
        self.own(1, self.GAVE)
        r = self.trade([{"product_id": self.GAVE, "name": "Gave Card", "agreed_value": 8}], [], cash_amount=8, cash_direction="received")
        self.assertEqual(r.status_code, 200, r.get_json())
        self.assertEqual(self.rows(), [])
        t = q("SELECT * FROM trades")[0]
        self.assertEqual((float(t["cash_amount"]), t["cash_direction"]), (8.0, "received"))

    def test_a_one_sided_trade_that_removes_nothing_says_so(self):
        r = self.trade([{"product_id": self.GAVE, "name": "Gave Card"}], [])
        self.assertEqual(r.get_json()["not_removed"], ["Gave Card"])

    def test_bad_cash_is_refused_and_nothing_is_saved(self):
        for extra in ({"cash_amount": -3, "cash_direction": "paid"}, {"cash_amount": "x", "cash_direction": "paid"}, {"cash_amount": 3, "cash_direction": "banana"}):
            self.assertEqual(self.trade([], [{"product_id": self.GOT, "name": "Got Card"}], **extra).status_code, 400, extra)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM trades")[0]["n"], 0)

    def listed(self):
        r = self.client.get("/trades")
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()["trades"][0]

    def test_the_list_makes_sense_with_an_empty_side(self):
        q("INSERT INTO price_history (product_id, price) VALUES (%s, 12), (%s, 10)", (self.GOT, self.GAVE))
        self.trade([], [{"product_id": self.GOT, "name": "Got Card"}])                      # a gift worth 12
        t = self.listed()
        self.assertEqual((t["gave_cards"], t["gave_market_total"], t["net_now"], t["pct_now"]), ([], None, 12.0, None))   # no percent: nothing was given, no divide by zero
        q("DELETE FROM trades")
        self.own(1, self.GAVE)
        self.trade([{"product_id": self.GAVE, "name": "Gave Card"}], [], cash_amount=15, cash_direction="received")        # sold a 10 card for 15
        t = self.listed()
        self.assertEqual((t["got_cards"], t["net_now"], t["pct_now"]), ([], 5.0, 50.0))

    def test_an_unpriced_card_with_an_empty_other_side_gives_no_numbers(self):
        self.trade([], [{"product_id": self.GOT, "name": "Got Card"}])                      # no price history at all
        t = self.listed()
        self.assertEqual((t["net_now"], t["pct_now"]), (None, None))

    def test_a_cash_only_loss_is_not_hidden(self):
        q("INSERT INTO price_history (product_id, price) VALUES (%s, 10)", (self.GAVE,))
        self.own(1, self.GAVE)
        self.trade([{"product_id": self.GAVE, "name": "Gave Card"}], [], cash_amount=4, cash_direction="received")
        self.assertEqual(self.listed()["net_now"], -6.0)

if __name__ == "__main__":
    unittest.main()
