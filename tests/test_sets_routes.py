"""sets_routes.py on a real (throwaway) MySQL: every sort, paging with no repeats or gaps, empty set, bad set name."""
import os
import sys
import unittest

import mysql.connector
from flask import Flask

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sets_routes as sr  # noqa: E402
from tempdb import TempDb  # noqa: E402

DB = TempDb()
CFG = None


class Limiter:
    def limit(self, rule):
        return lambda fn: fn


def setUpModule():
    global CFG
    try:
        CFG = DB.start()
    except Exception:
        DB.stop()
        raise
    if CFG is None:
        return
    c = mysql.connector.connect(**CFG)
    cur = c.cursor()
    cur.execute("""CREATE TABLE market_cards (poketrace_id VARCHAR(64) PRIMARY KEY, name VARCHAR(255), set_slug VARCHAR(80),
        set_name VARCHAR(120), card_number VARCHAR(40), rarity VARCHAR(80), image_url VARCHAR(500), avg DECIMAL(10,2),
        sale_count INT DEFAULT 0, variant VARCHAR(40))""")
    cur.execute("""CREATE TABLE sealed_products (id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(255), set_slug VARCHAR(100),
        set_name VARCHAR(150))""")
    rows = []
    # 120 cards in "big": equal prices and equal sale counts on purpose, so only the tie-break keeps the order stable
    for i in range(1, 121):
        rows.append((f"big-{i:03d}", "Pikachu" if i % 10 == 0 else f"Card {i}", "big", "Big Set", f"{i:03d}/120",
                     "Common" if i % 2 else "Rare", "u", 5.0 if i % 3 else None, 10 if i % 4 else 99, "Normal"))
    # a few with a real spread, a zero price, a letter number
    rows += [("s-1", "Charizard", "small", "Small Set", "004/102", "Holo Rare", "u", 900.00, 400, "Holofoil"),
             ("s-2", "Bulbasaur", "small", "Small Set", "044/102", "Common", "u", 1.25, 700, "Normal"),
             ("s-3", "Abra", "small", "Small Set", "043/102", "Common", "u", 0, 5, "Normal"),
             ("s-4", "Charmander", "small", "Small Set", "046/102", "Common", "u", None, 0, "Normal"),
             ("s-5", "Charizard", "small", "Small Set", "004/102", "Holo Rare", "u", 150.00, 90, "Reverse_Holofoil"),
             ("s-6", "Promo Zed", "small", "Small Set", "SWSH099", "Promo", "u", 3.00, 10, None),
             ("x-1", "Alakazam", "ex-old", "EX Old Set", "001/050", "Rare", "u", 7.0, 3, "Normal")]
    cur.executemany("INSERT INTO market_cards VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)", rows)
    cur.executemany("INSERT INTO sealed_products (name, set_slug, set_name) VALUES (%s,%s,%s)",
                    [("Old Booster Box", "old", "Old Set"), ("Old Tin", "old", "Old Set"), ("Lonely Box", "sealed-only", "Sealed Only")])
    c.commit()
    c.close()


def tearDownModule():
    DB.stop()


class SetsTest(unittest.TestCase):
    def setUp(self):
        if CFG is None:
            self.skipTest("mysqld is not installed")
        app = Flask(__name__)
        sr.init_app(app, db_config=CFG, limiter=Limiter(), server_error=lambda where: "boom")
        self.c = app.test_client()

    def cards(self, slug, **q):
        r = self.c.get(f"/sets/{slug}/cards", query_string=q)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        return r.get_json()

    def names(self, slug, **q):
        return [(c["name"], c["number"], c["variant"]) for c in self.cards(slug, **q)["cards"]]

    def test_list_has_every_set_with_counts_and_sealed(self):
        d = self.c.get("/sets/list").get_json()
        by = {s["slug"]: s for s in d["sets"]}
        self.assertEqual(d["total"], len(d["sets"]))
        self.assertEqual(by["big"]["cards"], 120)
        self.assertEqual(by["small"]["printings"], 6)
        self.assertEqual(by["small"]["cards"], 5)          # 004 twice, 043, 044, 046, SWSH099
        self.assertEqual(by["sealed-only"]["cards"], 0)
        self.assertEqual(by["sealed-only"]["sealed"], 1)

    def test_sealed_slug_without_ex_prefix_joins_the_card_set(self):
        d = self.c.get("/sets/list").get_json()
        by = {s["slug"]: s for s in d["sets"]}
        self.assertEqual(by["ex-old"]["sealed"], 2)
        self.assertNotIn("old", by)                         # not listed twice
        self.assertEqual(self.c.get("/sets/old/cards").get_json()["set"]["slug"], "ex-old")

    def test_list_search_and_order(self):
        names = [s["name"] for s in self.c.get("/sets/list").get_json()["sets"]]
        self.assertEqual(names, sorted(names, key=str.lower))   # no dates in the test: A to Z
        self.assertEqual([s["slug"] for s in self.c.get("/sets/list?q=small").get_json()["sets"]], ["small"])
        self.assertEqual(self.c.get("/sets/list?q=zzzz").get_json()["sets"], [])

    def test_default_order_is_card_number_and_includes_everything(self):
        d = self.cards("small")
        self.assertEqual(d["total"], 6)
        self.assertEqual([c["number"] for c in d["cards"]], ["004/102", "004/102", "043/102", "044/102", "046/102", "SWSH099"])

    def test_every_sort(self):
        self.assertEqual([c[0] for c in self.names("small", sort="name")],
                         ["Abra", "Bulbasaur", "Charizard", "Charizard", "Charmander", "Promo Zed"])
        selling = [c["sale_count"] for c in self.cards("small", sort="selling")["cards"]]
        self.assertEqual(selling, sorted(selling, reverse=True))
        high = [c["price"] for c in self.cards("small", sort="price_high")["cards"]]
        self.assertEqual(high, [900.0, 150.0, 3.0, 1.25, None, None])      # 0 and NULL last, "no price"
        low = [c["price"] for c in self.cards("small", sort="price_low")["cards"]]
        self.assertEqual(low, [1.25, 3.0, 150.0, 900.0, None, None])
        self.assertEqual(self.cards("small", sort="number")["sort"], "number")

    def test_best_match_default_with_search_and_number_without(self):
        self.assertEqual(self.cards("small")["sort"], "number")
        d = self.cards("small", q="char")
        self.assertEqual(d["sort"], "best")
        self.assertEqual(d["total"], 3)
        self.assertEqual({c["name"] for c in d["cards"]}, {"Charizard", "Charmander"})
        # name hits outrank a match only in the rarity text
        d = self.cards("small", q="common")
        self.assertEqual(d["total"], 3)
        self.assertEqual(self.cards("small", q="reverse")["cards"][0]["variant"], "Reverse Holofoil")
        self.assertEqual(self.cards("small", q="46/102")["total"], 1)

    def test_search_wildcards_are_plain_text(self):
        self.assertEqual(self.cards("small", q="%")["total"], 0)
        self.assertEqual(self.cards("small", q="c_a")["total"], 0)   # would match "Cha..." if _ were a wildcard

    def test_paging_has_no_repeats_and_no_gaps_in_every_sort(self):
        for sort in sr.SORTS:
            seen, offset = [], 0
            while True:
                d = self.cards("big", sort=sort, limit=17, offset=offset)
                self.assertEqual(d["total"], 120)
                seen += [c["id"] for c in d["cards"]]
                offset += len(d["cards"])
                if not d["has_more"]:
                    break
            self.assertEqual(len(seen), 120, sort)
            self.assertEqual(len(set(seen)), 120, sort)
            whole = [c["id"] for start in (0, 48, 96) for c in self.cards("big", sort=sort, limit=48, offset=start)["cards"]]
            self.assertEqual(seen, whole, sort)          # same order however it is cut into pages

    def test_paging_with_a_search(self):
        a = self.cards("big", q="pikachu", limit=5)
        b = self.cards("big", q="pikachu", limit=5, offset=5)
        self.assertEqual(a["total"], 12)
        self.assertEqual(len(set(c["id"] for c in a["cards"] + b["cards"])), 10)
        self.assertTrue(a["has_more"])

    def test_past_the_end_and_limits(self):
        d = self.cards("small", offset=500)
        self.assertEqual((d["cards"], d["total"], d["has_more"]), ([], 6, False))
        self.assertEqual(len(self.cards("big", limit=100000)["cards"]), 48)

    def test_empty_set_and_search_with_no_hits(self):
        d = self.cards("sealed-only")
        self.assertEqual((d["total"], d["cards"]), (0, []))
        self.assertEqual(d["set"]["sealed"], 1)
        self.assertEqual(self.cards("small", q="nothing-like-this")["total"], 0)

    def test_bad_set_name_and_bad_parameters(self):
        self.assertEqual(self.c.get("/sets/no-such-set/cards").status_code, 404)
        self.assertEqual(self.c.get("/sets/" + "x" * 500 + "/cards").status_code, 404)
        self.assertEqual(self.c.get("/sets/small/cards?sort=drop table").status_code, 400)
        self.assertEqual(self.c.get("/sets/small/cards?offset=abc").status_code, 400)
        self.assertEqual(self.c.get("/sets/small/cards?offset=-5").get_json()["offset"], 0)

    def test_prices_are_never_invented(self):
        by = {c["name"]: c for c in self.cards("small")["cards"]}
        self.assertIsNone(by["Abra"]["price"])             # 0 counts as no price
        self.assertIsNone(by["Charmander"]["price"])
        self.assertEqual(by["Bulbasaur"]["price"], 1.25)


if __name__ == "__main__":
    unittest.main()
