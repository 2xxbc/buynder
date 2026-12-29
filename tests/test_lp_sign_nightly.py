"""The 5 AM price job and LP+/LP-: it makes the plus/minus price only for cards someone owns with a sign, costs 0 extra PokeTrace requests for a plus
(Near mint is fetched for every card, Lightly played because it is owned) and 1 for a minus (Moderately played), respects its cap, and does nothing
extra before database change 017.   PokeTrace is faked; throwaway MySQL with the real schema."""
import os
import sys
import unittest
from datetime import date, timedelta
from unittest import mock

os.environ.setdefault("POKETRACE_API_KEY", "test-key")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import real_schema  # noqa: E402
import update_prices as up  # noqa: E402

DB = real_schema.Db()
q = DB.q
LEVEL = {"NEAR_MINT": 40.0, "LIGHTLY_PLAYED": 20.0, "MODERATELY_PLAYED": 8.0}
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def setUpModule():
    DB.up()


def tearDownModule():
    DB.down()


class Resp:
    def __init__(self, data):
        self.data, self.ok = data, True

    def json(self):
        return self.data


def fake_call(log):
    def call(path, params=None):
        log.append(path)
        parts = path.strip("/").split("/")
        if len(parts) == 2:                                           # /cards/<id>
            return Resp({"data": {"image": "", "prices": {"tcgplayer": {c: {"avg": v, "lastUpdated": date.today().isoformat(), "saleCount": 9} for c, v in LEVEL.items()}}}})
        cond = parts[3]                                                # /cards/<id>/prices/<cond>/history
        day = (date.today() - timedelta(days=1)).isoformat()
        return Resp({"data": [{"date": day, "source": "tcgplayer", "saleCount": 5, "low": LEVEL[cond], "high": LEVEL[cond], "avg": LEVEL[cond]}] if cond in LEVEL else []})
    return call


class Nightly(unittest.TestCase):
    def setUp(self):
        if DB.cfg is None:
            self.skipTest("mysqld is not installed")
        for t in ("collection", "product_lp_sign_prices", "product_condition_prices", "price_history", "products", "users"):
            q(f"DELETE FROM {t}")
        q("INSERT INTO users (id, username, email, password_hash) VALUES (1,'ann','a@x.com','x')")
        for pid, name in ((1, "A plus"), (2, "B minus"), (3, "C plain"), (4, "D near mint")):
            q("INSERT INTO products (id, user_id, on_watchlist, name, set_name, poketrace_id, poketrace_history) VALUES (%s,1,0,%s,'S',%s,'[]')", (pid, name, f"id-{pid}"))
        rows = ((1, "LIGHTLY_PLAYED", "+"), (2, "LIGHTLY_PLAYED", "-"), (3, "LIGHTLY_PLAYED", None), (4, "NEAR_MINT", None))
        for pid, cond, sign in rows:
            q("INSERT INTO collection (user_id, product_id, quantity, price_paid, card_condition, condition_sign) VALUES (1,%s,1,1,%s,%s)", (pid, cond, sign))
        up.db_config = DB.cfg

    def run_job(self, **patches):
        log = []
        old = {k: getattr(up, k) for k in patches}
        for k, v in patches.items():
            setattr(up, k, v)
        try:
            with mock.patch.object(up, "call", fake_call(log)):
                up.update_all_prices()
        finally:
            for k, v in old.items():
                setattr(up, k, v)
        return log

    def test_plus_costs_nothing_extra_minus_costs_one_and_only_signed_cards_get_a_row(self):
        log = self.run_job()
        self.assertEqual(len(log), 4 * 2 + 3 + 1, log)                      # detail + Near mint for 4 cards, Lightly played for 3 owned, Moderately played once (the minus)
        self.assertEqual([p for p in log if "MODERATELY_PLAYED" in p], ["/cards/id-2/prices/MODERATELY_PLAYED/history"])
        rows = {(r["product_id"], r["sign"]): (float(r["price"]), r["status"]) for r in q("SELECT * FROM product_lp_sign_prices")}
        self.assertEqual(rows, {(1, "+"): (30.0, "ok"), (2, "-"): (14.0, "ok")})
        plain = q("SELECT price FROM product_condition_prices WHERE product_id = 3 AND card_condition = 'LIGHTLY_PLAYED'")
        self.assertEqual(float(plain[0]["price"]), 20.0)                    # the plain Lightly played price is stored as before

    def test_a_second_minus_on_the_same_card_costs_nothing_more_and_a_plus_next_to_it_too(self):
        q("INSERT INTO collection (user_id, product_id, quantity, price_paid, card_condition, condition_sign) VALUES (1,2,1,1,'LIGHTLY_PLAYED','+')")
        log = self.run_job()
        self.assertEqual(len(log), 12, log)
        self.assertEqual({(r["product_id"], r["sign"]) for r in q("SELECT * FROM product_lp_sign_prices")}, {(1, "+"), (2, "-"), (2, "+")})

    def test_the_cap_leaves_the_minus_on_the_plain_price_and_says_not_loaded(self):
        log = self.run_job(SIGN_EXTRA_MAX=0)
        self.assertEqual(len(log), 11)
        r = q("SELECT status, reason FROM product_lp_sign_prices WHERE sign = '-'")[0]
        self.assertEqual((r["status"], r["reason"]), ("fallback", "not_loaded"))

    def test_nobody_owning_a_sign_means_no_extra_requests(self):
        q("UPDATE collection SET condition_sign = NULL")
        log = self.run_job()
        self.assertEqual(len(log), 4 * 2 + 3, log)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM product_lp_sign_prices")[0]["n"], 0)

    def test_zz_before_the_database_change_the_job_does_what_it_always_did(self):
        for st in real_schema.stmts(os.path.join(ROOT, "db", "undo", "017_condition_sign_undo.sql")):
            q(st)
        log = self.run_job()
        self.assertEqual(len(log), 4 * 2 + 3, log)
        self.assertEqual(q("SELECT COUNT(*) AS n FROM product_condition_prices")[0]["n"], 7)   # Near mint for the 4 cards + Lightly played for the 3 owned ones, as always
