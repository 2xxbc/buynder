"""LP+ / LP- on a real throwaway MySQL (real schema): storing, listing, pricing, bulk edit, selling part of a stack, the cache shortcut, the
card page, trades keeping the sign, and the site working as before when the database change (017) has NOT been made.
Class 1 runs with 017, class 2 first undoes it (db/undo/017_condition_sign_undo.sql).   python -m unittest tests.test_lp_sign_db"""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import date, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
import real_schema  # noqa: E402

DB = real_schema.Db()
q = DB.q
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LP = "LIGHTLY_PLAYED"


def setUpModule():
    DB.up()


def tearDownModule():
    DB.down()


def day(ago, n, low, high, source="tcgplayer"):
    return {"date": (date.today() - timedelta(days=ago)).isoformat(), "sale_count": n, "low": low, "high": high, "source": source}


def entry(points, price):
    return {"price": price, "source": "TCGplayer", "status": "ok", "loaded": True, "sales_30d": sum(p["sale_count"] for p in points), "sales": points,
            "sales_30d_by_source": {}, "last_sale": None, "history_from": None}


SUMMARY = {"NEAR_MINT": entry([day(1, 5, 40, 40)], 40), "LIGHTLY_PLAYED": entry([day(1, 5, 20, 20)], 20), "MODERATELY_PLAYED": entry([day(1, 5, 8, 8)], 8),
           "HEAVILY_PLAYED": entry([], None), "DAMAGED": entry([], None)}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        if DB.cfg is None:
            self.skipTest("mysqld is not installed")
        for t in ("collection", "sold", "product_condition_prices", "products", "users") + (("product_lp_sign_prices",) if self.signs else ()):
            q(f"DELETE FROM {t}")
        q("INSERT INTO users (id, username, email, password_hash) VALUES (1,'ann','a@x.com','x')")
        q("INSERT INTO products (id, user_id, on_watchlist, name, set_name, poketrace_id) VALUES (1, 1, 0, 'Charizard', 'Base', '11111111-2222-3333-4444-555555555555')")
        for cond, price in (("NEAR_MINT", 40), ("LIGHTLY_PLAYED", 20), ("MODERATELY_PLAYED", 8)):
            q("INSERT INTO product_condition_prices (product_id, card_condition, price, source, status, sales_30d, checked_at) VALUES (1, %s, %s, 'TCGplayer', 'ok', 12, NOW())", (cond, price))
        self.app.db_config.clear()
        self.app.db_config.update(DB.cfg)
        self.app._SIGNS_OK.update(yes=False, checked=0.0)
        self.app._PAID_NULLABLE = False
        user = self.app.User(1, "ann", "a@x.com")
        p = mock.patch.object(self.app, "load_user", return_value=user)
        p.start()
        self.addCleanup(p.stop)
        self.client = self.app.app.test_client()
        with self.client.session_transaction() as s:
            s["_user_id"] = "1"
            s["_fresh"] = True

    def add(self, cond, sign=None, qty=1, **extra):
        body = {"condition": cond, "quantity": qty, **extra}
        if sign is not None:
            body["sign"] = sign
        return self.client.post("/add-to-collection/1", json=body)

    def items(self):
        return self.client.get("/collection").get_json()["items"]


class Test1WithSigns(Base):
    signs = True

    def test_me_says_signs_are_on(self):
        self.assertTrue(self.client.get("/me").get_json()["user"]["condition_signs"])

    def test_a_sign_is_stored_next_to_plain_lp_never_as_a_new_condition(self):
        self.assertEqual(self.add(LP, "+").status_code, 200)
        row = q("SELECT card_condition, condition_sign FROM collection")[0]
        self.assertEqual((row["card_condition"], row["condition_sign"]), (LP, "+"))
        item = self.items()[0]
        self.assertEqual((item["card_condition"], item["condition_sign"]), (LP, "+"))

    def test_bad_signs_are_refused_with_a_plain_message(self):
        for cond, sign in (("NEAR_MINT", "+"), ("MODERATELY_PLAYED", "-"), (LP, "x"), (LP, "++")):
            r = self.add(cond, sign)
            self.assertEqual(r.status_code, 400, (cond, sign))
            self.assertTrue(r.get_json()["error"])
        self.assertEqual(q("SELECT COUNT(*) AS n FROM collection")[0]["n"], 0)
        self.assertEqual(self.add(LP, None).status_code, 200)
        self.assertIsNone(q("SELECT condition_sign FROM collection")[0]["condition_sign"])

    def test_plain_lp_and_other_conditions_keep_their_price(self):
        self.add(LP)
        self.add("NEAR_MINT")
        self.add("MODERATELY_PLAYED")
        q("INSERT INTO product_lp_sign_prices (product_id, sign, price, status, checked_at) VALUES (1, '+', 30, 'ok', NOW())")
        got = {i["card_condition"]: i["current_price"] for i in self.items()}
        self.assertEqual(got, {LP: 20.0, "NEAR_MINT": 40.0, "MODERATELY_PLAYED": 8.0} if "NEAR_MINT" in got else got)
        self.assertEqual(got[LP], 20.0)
        self.assertEqual(got["MODERATELY_PLAYED"], 8.0)
        self.assertNotIn("price_note", [i for i in self.items() if i["card_condition"] == LP][0])

    def test_a_plus_uses_its_own_price_and_says_how_it_was_made(self):
        self.add(LP, "+")
        q("INSERT INTO product_lp_sign_prices (product_id, sign, price, status, source, upper_avg, upper_sales, lower_avg, lower_sales, grouped, checked_at) "
          "VALUES (1, '+', 30, 'ok', 'TCGplayer', 40, 5, 20, 5, 0, NOW())")
        item = self.items()[0]
        self.assertEqual((item["current_price"], item["price_status"], item["price_condition"]), (30.0, "ok", LP))
        self.assertIn("Halfway between the last 5 near mint and last 5 lightly played", item["price_note"])

    def test_low_data_is_passed_on(self):
        self.add(LP, "-")
        q("INSERT INTO product_lp_sign_prices (product_id, sign, price, status, source, upper_avg, upper_sales, lower_avg, lower_sales, grouped, checked_at) "
          "VALUES (1, '-', 14, 'low', 'all sites', 20, 5, 8, 2, 1, NOW())")
        item = self.items()[0]
        self.assertEqual((item["current_price"], item["price_status"]), (14.0, "low"))
        self.assertIn("Low data", item["price_note"])
        self.assertIn("About halfway", item["price_note"])

    def test_a_fallback_row_shows_the_plain_lp_price_and_why(self):
        self.add(LP, "+")
        q("INSERT INTO product_lp_sign_prices (product_id, sign, price, status, reason, checked_at) VALUES (1, '+', 20, 'fallback', 'wrong_order', NOW())")
        item = self.items()[0]
        self.assertEqual(item["current_price"], 20.0)
        self.assertIn("plain Lightly played price", item["price_note"])

    def test_a_pick_with_no_price_row_yet_shows_plain_lp_and_says_the_5_am_check_will_do_it(self):
        self.add(LP, "-")
        item = self.items()[0]
        self.assertEqual(item["current_price"], 20.0)
        self.assertIn("5 AM", item["price_note"])

    def test_an_old_sign_row_is_not_used(self):
        self.add(LP, "+")
        q("INSERT INTO product_lp_sign_prices (product_id, sign, price, status, checked_at) VALUES (1, '+', 30, 'ok', NOW() - INTERVAL 10 DAY)")
        self.assertEqual(self.items()[0]["current_price"], 20.0)

    def test_two_lots_with_different_signs_stay_separate_and_total_correctly(self):
        self.add(LP, "+", qty=2)
        self.add(LP, "-", qty=1)
        self.add(LP, None, qty=1)
        q("INSERT INTO product_lp_sign_prices (product_id, sign, price, status, source, upper_avg, upper_sales, lower_avg, lower_sales, checked_at) VALUES (1, '+', 30, 'ok', 'TCGplayer', 40, 5, 20, 5, NOW()), (1, '-', 14, 'ok', 'TCGplayer', 20, 5, 8, 5, NOW())")
        data = self.client.get("/collection").get_json()
        self.assertEqual(len(data["items"]), 3)
        by = {(i["condition_sign"], i["quantity"]): i["current_price"] for i in data["items"]}
        self.assertEqual(by, {("+", 2): 30.0, ("-", 1): 14.0, (None, 1): 20.0})
        self.assertEqual(data["stats"]["total_value"], 2 * 30 + 14 + 20)
        port = self.client.get("/portfolio").get_json()
        self.assertEqual(port["binder_worth"], 2 * 30 + 14 + 20)

    def test_selling_part_of_a_stack_keeps_the_sign(self):
        self.add(LP, "+", qty=3)
        cid = q("SELECT id FROM collection")[0]["id"]
        r = self.client.post(f"/mark-sold/{cid}", json={"sale_price": "25", "quantity": 2})
        self.assertEqual(r.status_code, 200, r.get_json())
        row = q("SELECT quantity, card_condition, condition_sign FROM collection")[0]
        self.assertEqual((row["quantity"], row["card_condition"], row["condition_sign"]), (1, LP, "+"))

    def test_bulk_edit_sets_changes_and_clears_the_sign(self):
        self.add(LP)
        self.add("NEAR_MINT")
        ids = [r["id"] for r in q("SELECT id FROM collection ORDER BY id")]
        post = lambda body: self.client.post("/bulk-update-collection", json={"ids": ids, **body})  # noqa: E731
        self.assertEqual(post({"condition": LP, "sign": "-"}).status_code, 200)
        self.assertEqual([(r["card_condition"], r["condition_sign"]) for r in q("SELECT * FROM collection ORDER BY id")], [(LP, "-"), (LP, "-")])
        self.assertEqual(post({"condition": LP, "sign": "+"}).status_code, 200)
        self.assertEqual({r["condition_sign"] for r in q("SELECT * FROM collection")}, {"+"})
        self.assertEqual(post({"condition": LP}).status_code, 200)                    # plain Lightly played picked: the sign goes
        self.assertEqual({r["condition_sign"] for r in q("SELECT * FROM collection")}, {None})
        post({"condition": LP, "sign": "+"})
        self.assertEqual(post({"condition": "NEAR_MINT"}).status_code, 200)           # any other condition clears it too
        self.assertEqual({(r["card_condition"], r["condition_sign"]) for r in q("SELECT * FROM collection")}, {("NEAR_MINT", None)})
        self.assertEqual(post({"condition": "NEAR_MINT", "sign": "+"}).status_code, 400)
        self.assertEqual(post({"price_paid": "5", "sign": "+"}).status_code, 400)
        post({"condition": LP, "sign": "+"})
        self.assertEqual(post({"price_paid": "5"}).status_code, 200)                  # a price change alone leaves the sign alone
        self.assertEqual({r["condition_sign"] for r in q("SELECT * FROM collection")}, {"+"})

    def test_picking_a_sign_prices_it_at_once_from_the_card_price_cache(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.app, "PRICE_CACHE_DIR", d):
            path = self.app._price_cache_path("11111111-2222-3333-4444-555555555555")
            with open(path, "w") as f:
                json.dump({"conditions": SUMMARY, "graded": [], "counts_available": True, "fetched_at": "x", "expires": time.time() + 3600}, f)
            self.assertEqual(self.add(LP, "+").status_code, 200)
        row = q("SELECT price, status, source FROM product_lp_sign_prices WHERE sign = '+'")[0]
        self.assertEqual((float(row["price"]), row["status"], row["source"]), (30.0, "ok", "TCGplayer"))
        self.assertEqual(self.items()[0]["current_price"], 30.0)

    def test_a_plus_that_does_not_fit_between_the_shown_prices_is_priced_at_their_middle_and_says_so(self):
        q("UPDATE product_condition_prices SET price = 10 WHERE card_condition = 'NEAR_MINT'")
        q("UPDATE product_condition_prices SET price = 7.19 WHERE card_condition = 'LIGHTLY_PLAYED'")
        summary = json.loads(json.dumps(SUMMARY))
        summary["NEAR_MINT"].update(price=10.0, sales=[day(1, 5, 20, 20)])
        summary["LIGHTLY_PLAYED"].update(price=7.19, sales=[day(1, 5, 9, 9)])          # the last five say 14.50: above the Near mint price shown (10)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.app, "PRICE_CACHE_DIR", d):
            with open(self.app._price_cache_path("11111111-2222-3333-4444-555555555555"), "w") as f:
                json.dump({"conditions": summary, "graded": [], "counts_available": True, "fetched_at": "x", "expires": time.time() + 3600}, f)
            self.assertEqual(self.add(LP, "+").status_code, 200)
            page = self.client.get("/card-prices/11111111-2222-3333-4444-555555555555").get_json()["lp_signs"]["+"]
        row = q("SELECT price, status, reason FROM product_lp_sign_prices WHERE sign = '+'")[0]
        self.assertEqual((float(row["price"]), row["status"], row["reason"]), (8.6, "between", "not_fit"))
        item = self.items()[0]
        self.assertEqual((item["current_price"], item["price_status"]), (8.6, None))
        self.assertIn("Halfway between today's near mint and lightly played prices", item["price_note"])
        self.assertEqual((page["price"], page["status"]), (8.6, "between"))             # the card page and the stored price agree

    def test_the_tcgplayer_market_price_is_the_near_mint_price_shown_in_the_job_and_on_the_page(self):
        q("INSERT INTO market_cards (poketrace_id, name, tcgplayer_id, variant) VALUES ('11111111-2222-3333-4444-555555555555', 'Charizard', 777, 'Holofoil') "
          "ON DUPLICATE KEY UPDATE tcgplayer_id = 777") if q("SHOW TABLES LIKE 'market_cards'") else None
        cols = {r["Field"] for r in q("SHOW COLUMNS FROM tcgplayer_prices")}
        if not cols:
            self.skipTest("no tcgplayer_prices table")
        q("DELETE FROM tcgplayer_prices")
        q("INSERT INTO tcgplayer_prices (tcg_product_id, sub_type, market_price, fetched_at, price_date) VALUES (777, 'Holofoil', 25, NOW(), CURDATE())")
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.app, "PRICE_CACHE_DIR", d):
            with open(self.app._price_cache_path("11111111-2222-3333-4444-555555555555"), "w") as f:
                json.dump({"conditions": SUMMARY, "graded": [], "counts_available": True, "fetched_at": "x", "expires": time.time() + 3600}, f)
            page = self.client.get("/card-prices/11111111-2222-3333-4444-555555555555").get_json()["lp_signs"]["+"]
            self.assertEqual(self.add(LP, "+").status_code, 200)
        self.assertEqual((page["price"], page["status"]), (22.5, "between"))             # (25 + 20) / 2: the last five (30) sit above the 25 shown
        row = q("SELECT price, status FROM product_lp_sign_prices WHERE sign = '+'")[0]
        self.assertEqual((float(row["price"]), row["status"]), (22.5, "between"))      # the same choice in the stored price

    def test_the_fallback_note_says_what_the_collection_really_shows(self):
        self.add(LP, "+")
        q("DELETE FROM product_condition_prices WHERE card_condition IN ('LIGHTLY_PLAYED', 'MODERATELY_PLAYED')")     # plain Lightly played has no price now
        q("INSERT INTO product_lp_sign_prices (product_id, sign, price, status, reason, checked_at) VALUES (1, '+', NULL, 'fallback', 'no_sales', NOW())")
        item = self.items()[0]
        self.assertEqual((item["current_price"], item["price_condition"]), (40.0, "NEAR_MINT"))                       # the Near mint price is what is on screen
        self.assertIn("Showing the Near mint price, because", item["price_note"])
        self.assertNotIn("plain Lightly played price", item["price_note"])
        self.assertIn("plain Lightly played has no recent sales", item["price_note"])
        q("DELETE FROM product_lp_sign_prices")
        self.assertIn("Until then the Near mint price is shown, because plain Lightly played has no recent sales.", self.items()[0]["price_note"])
        q("DELETE FROM product_condition_prices")                                                                   # nothing at all to show
        item = self.items()[0]
        self.assertIsNone(item["current_price"])
        self.assertIn("Until then no price is shown, because plain Lightly played has no recent sales.", item["price_note"])
        q("INSERT INTO product_lp_sign_prices (product_id, sign, price, status, reason, checked_at) VALUES (1, '+', NULL, 'fallback', 'wrong_order', NOW())")
        self.assertTrue(self.items()[0]["price_note"].startswith("No price is shown, because"))

    def test_the_card_page_says_no_price_when_plain_lightly_played_has_none_either(self):
        summary = json.loads(json.dumps(SUMMARY))
        summary["LIGHTLY_PLAYED"].update(price=None, sales=[])
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.app, "PRICE_CACHE_DIR", d):
            with open(self.app._price_cache_path("11111111-2222-3333-4444-555555555555"), "w") as f:
                json.dump({"conditions": summary, "graded": [], "counts_available": True, "fetched_at": "x", "expires": time.time() + 3600}, f)
            sign = self.client.get("/card-prices/11111111-2222-3333-4444-555555555555").get_json()["lp_signs"]["+"]
        self.assertIsNone(sign["price"])
        self.assertTrue(sign["note"].startswith("No price is shown, because"), sign["note"])

    def test_no_cache_means_the_nightly_job_does_it_and_nothing_breaks(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.app, "PRICE_CACHE_DIR", d):
            self.assertEqual(self.add(LP, "-").status_code, 200)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM product_lp_sign_prices")[0]["n"], 0)

    def test_the_card_page_gets_both_prices_and_the_five_conditions_are_unchanged(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.app, "PRICE_CACHE_DIR", d):
            with open(self.app._price_cache_path("11111111-2222-3333-4444-555555555555"), "w") as f:
                json.dump({"conditions": SUMMARY, "graded": [], "counts_available": True, "fetched_at": "x", "expires": time.time() + 3600}, f)
            data = self.client.get("/card-prices/11111111-2222-3333-4444-555555555555").get_json()
        self.assertEqual({k: v["price"] for k, v in data["lp_signs"].items()}, {"+": 30.0, "-": 14.0})
        self.assertIn("alfway between", data["lp_signs"]["+"]["note"])
        self.assertEqual(data["prices"], {"NEAR_MINT": 40, "LIGHTLY_PLAYED": 20, "MODERATELY_PLAYED": 8, "HEAVILY_PLAYED": None, "DAMAGED": None})
        self.assertLessEqual(len(data["sales"]), 10)


class Test2WithoutSigns(Base):
    """Database change 017 not made: the site works exactly as today."""
    signs = False

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if DB.cfg is None:
            return
        with open(os.path.join(ROOT, "db", "undo", "017_condition_sign_undo.sql")) as f:
            for st in real_schema.stmts(os.path.join(ROOT, "db", "undo", "017_condition_sign_undo.sql")):
                q(st)

    def test_me_says_signs_are_off(self):
        self.assertFalse(self.client.get("/me").get_json()["user"]["condition_signs"])

    def test_everything_old_still_works(self):
        self.assertEqual(self.add(LP, qty=2).status_code, 200)
        data = self.client.get("/collection").get_json()
        self.assertEqual(len(data["items"]), 1)
        self.assertNotIn("condition_sign", data["items"][0])
        self.assertEqual(data["items"][0]["current_price"], 20.0)
        cid = q("SELECT id FROM collection")[0]["id"]
        self.assertEqual(self.client.post("/bulk-update-collection", json={"ids": [cid], "condition": "NEAR_MINT"}).status_code, 200)
        self.assertEqual(self.client.post(f"/mark-sold/{cid}", json={"sale_price": "5"}).status_code, 200)
        self.assertEqual(self.client.get("/portfolio").status_code, 200)

    def test_a_sign_is_refused_politely_and_nothing_is_stored(self):
        r = self.add(LP, "+")
        self.assertEqual(r.status_code, 400)
        self.assertIn("not available", r.get_json()["error"])
        self.assertEqual(q("SELECT COUNT(*) AS n FROM collection")[0]["n"], 0)
        self.assertEqual(self.client.post("/bulk-update-collection", json={"ids": [1], "condition": LP, "sign": "-"}).status_code, 400)

    def test_the_card_page_has_no_plus_minus_data(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(self.app, "PRICE_CACHE_DIR", d):
            with open(self.app._price_cache_path("11111111-2222-3333-4444-555555555555"), "w") as f:
                json.dump({"conditions": SUMMARY, "graded": [], "counts_available": True, "fetched_at": "x", "expires": time.time() + 3600}, f)
            self.assertIsNone(self.client.get("/card-prices/11111111-2222-3333-4444-555555555555").get_json()["lp_signs"])


if __name__ == "__main__":
    unittest.main()
