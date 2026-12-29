"""LP+ / LP- in trade offers between friends: the sign is shown on the offer, travels with the card to the other person's collection, and a card whose sign
was changed after the offer was sent is "Card changed" (nothing moves). Uses the helpers of test_friend_trades on a throwaway MySQL that HAS database change 017."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import realschema  # noqa: E402
import test_friend_trades as ft  # noqa: E402

ANN, BO = ft.ANN, ft.BO
q = ft.q


def setUpModule():
    ft.CFG = ft.DB.start()
    if ft.CFG is not None:
        realschema.load(ft.CFG)               # ALL migrations, 017 included


def tearDownModule():
    ft.DB.stop()


class SignTrades(ft.FriendTradesTest):
    def own_signed(self, uid, name, ptid, sign, qty=1):
        cid, pid = self.own(uid, name, ptid, qty=qty, paid=3.0, cond="LIGHTLY_PLAYED")
        q("UPDATE collection SET condition_sign = %s WHERE id = %s", (sign, cid))
        return cid, pid

    def test_the_sign_is_on_the_offer_and_travels_with_the_card(self):
        a, _ = self.own_signed(ANN, "Aaa", "pt-a", "+")
        self.share(BO)
        b, _ = self.own_signed(BO, "Bbb", "pt-b", "-")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"collection_id": b}])
        self.assertEqual({r["card_name"]: r["condition_sign"] for r in q("SELECT * FROM trade_offer_items")}, {"Aaa": "+", "Bbb": "-"})
        shown = self.client(BO).get("/trade-offers").get_json()
        text = str(shown)
        self.assertIn("'condition_sign': '+'", text)
        self.assertIn("'condition_sign': '-'", text)
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 200, r.get_json())
        ann, bo = self.coll(ANN), self.coll(BO)
        self.assertEqual([(x["name"], x["card_condition"], x["condition_sign"]) for x in ann], [("Bbb", "LIGHTLY_PLAYED", "-")])
        self.assertEqual([(x["name"], x["card_condition"], x["condition_sign"]) for x in bo], [("Aaa", "LIGHTLY_PLAYED", "+")])

    def test_a_plain_card_stays_plain(self):
        a, _ = self.own(ANN, "Aaa", "pt-a", cond="LIGHTLY_PLAYED")
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b", cond="NEAR_MINT")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"collection_id": b}])
        self.assertEqual(self.accept(BO, oid).status_code, 200)
        self.assertEqual({x["condition_sign"] for x in self.coll(ANN) + self.coll(BO)}, {None})

    def test_a_sign_changed_after_the_offer_stops_the_trade(self):
        a, _ = self.own_signed(ANN, "Aaa", "pt-a", "+")
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b")
        oid = self.send(ANN, BO, [{"collection_id": a}], [{"collection_id": b}])
        q("UPDATE collection SET condition_sign = '-' WHERE id = %s", (a,))              # Ann picks minus after sending
        r = self.accept(BO, oid)
        self.assertEqual(r.status_code, 409, r.get_json())
        self.assertIn("Card changed", r.get_json()["error"])
        self.assertEqual(len(self.coll(ANN)), 1)                                          # nothing moved
        q("UPDATE collection SET condition_sign = '+' WHERE id = %s", (a,))              # back to what the offer showed: it goes through
        self.assertEqual(self.accept(BO, oid).status_code, 200)

    def test_two_signed_lots_of_one_card_are_two_different_copies_to_pick(self):
        a1, pid = self.own_signed(ANN, "Aaa", "pt-a", "+")
        q("INSERT INTO collection (user_id, product_id, quantity, price_paid, card_condition, condition_sign) VALUES (%s,%s,1,3,'LIGHTLY_PLAYED','-')", (ANN, pid))
        a2 = q("SELECT MAX(id) AS i FROM collection")[0]["i"]
        self.share(BO)
        b, _ = self.own(BO, "Bbb", "pt-b")
        oid = self.send(ANN, BO, [{"collection_id": a2}], [{"collection_id": b}])
        self.assertEqual(self.accept(BO, oid).status_code, 200)
        self.assertEqual([x["condition_sign"] for x in self.coll(BO)], ["-"])             # the minus lot went, the plus lot stayed
        self.assertEqual(sorted(x["condition_sign"] or "" for x in self.coll(ANN) if x["name"] == "Aaa"), ["+"])


for _n in dir(ft.FriendTradesTest):             # only my four tests run here, not the inherited ones again
    if _n.startswith("test_") and _n not in SignTrades.__dict__:
        setattr(SignTrades, _n, None)

if __name__ == "__main__":
    unittest.main()
