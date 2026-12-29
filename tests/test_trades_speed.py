"""GET /trades: one query for all the trade cards and one for their latest prices (it used to be three queries per trade).
The answer must be the same as the old way for every card: newest price, the OLDER row when two prices share a time, a card with no price (market_now null),
a card with no product id, a trade with no cards.  Real MySQL (real schema), fresh worker."""
import os
import sys
import unittest
from unittest import mock

import bcrypt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
import real_schema  # noqa: E402

DB = real_schema.Db()
q = DB.q


def setUpModule():
    DB.up()


def tearDownModule():
    DB.down()


class TradesSpeed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        if DB.cfg is None:
            self.skipTest("mysqld is not installed")
        for t in ("trade_items", "trades", "price_history", "collection", "products", "users"):
            q(f"DELETE FROM {t}")
        h = bcrypt.hashpw(b"pw-123456", bcrypt.gensalt(4)).decode()
        q("INSERT INTO users (id, username, email, password_hash) VALUES (1,'ann','a@x.com',%s)", (h,))
        self.app.db_config.clear()
        self.app.db_config.update(DB.cfg)
        user = self.app.User(1, "ann", "a@x.com")
        p = mock.patch.object(self.app, "load_user", return_value=user)
        p.start()
        self.addCleanup(p.stop)
        self.client = self.app.app.test_client()
        with self.client.session_transaction() as s:
            s["_user_id"] = "1"
            s["_fresh"] = True

    def build(self, n=60):
        for i in range(1, 9):
            q("INSERT INTO products (id, user_id, on_watchlist, name, set_name, poketrace_id) VALUES (%s, 1, 0, %s, 'S', %s)", (i, f"Card {i}", f"pt-{i}"))
        q("INSERT INTO price_history (product_id, price, recorded_at) VALUES (1, 5, '2026-12-01 03:00:00'), (1, 7, '2026-12-02 03:00:00')")        # newest wins: 7
        q("INSERT INTO price_history (product_id, price, recorded_at) VALUES (2, 10, '2026-12-02 03:00:00'), (2, 99, '2026-12-02 03:00:00')")       # a tie: the older row (10)
        q("INSERT INTO price_history (product_id, price, recorded_at) VALUES (3, 4.5, '2026-11-01 03:00:00')")
        for i in range(n):                                                                               # products 4..8: no price at all
            q("INSERT INTO trades (id, user_id, trade_date, cash_amount, cash_direction) VALUES (%s, 1, '2026-12-01', %s, %s)", (100 + i, i % 4, ("none", "paid", "received", "none")[i % 4]))
            q("INSERT INTO trade_items (trade_id, side, product_id, card_name, agreed_value) VALUES (%s,'gave',%s,%s,%s), (%s,'got',%s,%s,NULL)",
              (100 + i, 1 + i % 8, f"Card {1 + i % 8}", 5, 100 + i, 1 + (i * 3) % 8, f"Card {1 + (i * 3) % 8}"))
        q("INSERT INTO trades (id, user_id, trade_date) VALUES (900, 1, '2026-12-02')")                 # a trade with no cards at all
        q("INSERT INTO trade_items (trade_id, side, product_id, card_name) VALUES (900, 'got', NULL, 'Typed by name')")

    def old_way(self, trades):
        """What the old route computed for each card's market_now, one query per card."""
        c = self.app.mysql.connector.connect(**DB.cfg)
        cur = c.cursor(dictionary=True)
        out = {}
        for t in trades:
            cur.execute("SELECT product_id FROM trade_items WHERE trade_id = %s ORDER BY id", (t["id"],))
            out[t["id"]] = [self.app._current_price(cur, r["product_id"]) for r in cur.fetchall()]
        c.close()
        return out

    def test_prices_are_the_same_as_the_one_card_way(self):
        self.build()
        self.app._PAID_NULLABLE = False
        r = self.client.get("/trades")
        self.assertEqual(r.status_code, 200, r.get_json())
        trades = r.get_json()["trades"]
        self.assertEqual(len(trades), 61)
        old = self.old_way(trades)
        for t in trades:
            seen = [c["market_now"] for c in t["gave_cards"]] + [c["market_now"] for c in t["got_cards"]]
            self.assertEqual(sorted(seen, key=lambda v: (v is None, v)), sorted(old[t["id"]], key=lambda v: (v is None, v)), t["id"])
        by_id = {t["id"]: t for t in trades}
        self.assertEqual(by_id[100]["gave_cards"][0]["market_now"], 7.0)            # card 1: the newest price
        self.assertEqual(by_id[101]["gave_cards"][0]["market_now"], 10.0)           # card 2: two prices at the same time, the older row, like before
        self.assertIsNone(by_id[103]["gave_cards"][0]["market_now"])                # card 4: no price at all
        self.assertEqual(by_id[900]["got_cards"][0]["market_now"], None)            # typed by name: no product

    def test_few_queries_however_many_trades(self):
        self.build(n=120)
        seen = []
        real = self.app.mysql.connector.connect

        def counting(**kw):
            conn = real(**kw)
            orig = conn.cursor

            def cursor(*a, **k):
                cur = orig(*a, **k)
                ex = cur.execute

                def execute(sql, *aa, **kk):
                    seen.append(" ".join(str(sql).split())[:60])
                    return ex(sql, *aa, **kk)
                cur.execute = execute
                return cur
            conn.cursor = cursor
            return conn

        with mock.patch.object(self.app.mysql.connector, "connect", counting):
            r = self.client.get("/trades")
        self.assertEqual(r.status_code, 200)
        mine = [s for s in seen if "trade_items" in s or "price_history" in s or "FROM trades" in s]
        self.assertLessEqual(len(mine), 4, mine)                  # trades, items, prices (one chunk each; was 1 + 3 per trade = 361)

    def test_no_trades_is_an_empty_list(self):
        r = self.client.get("/trades")
        self.assertEqual((r.status_code, r.get_json()), (200, {"trades": []}))


if __name__ == "__main__":
    unittest.main()
