"""tcg_prices.py and tcgcsv_sync.py matching, with fakes (no database, no network).
Run:  venv/bin/python -m unittest discover -s tests"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tcg_prices  # noqa: E402
import tcgcsv_sync as sync  # noqa: E402


class Cur:
    def __init__(self, ready=True, rows=()):
        self.ready, self.rows, self.sql = ready, list(rows), []

    def execute(self, sql, args=()):
        self.sql.append((sql, args))
        self.last = sql

    def fetchone(self):
        return {"n": 1 if self.ready else 0}

    def fetchall(self):
        return self.rows


class MatchTest(unittest.TestCase):
    def product(self, pid, name, number):
        return {"productId": pid, "name": name, "cleanName": name, "extendedData": [{"name": "Number", "value": number}]}

    def test_normalizers(self):
        self.assertEqual(sync.norm_set("ME: 30th Celebration"), sync.norm_set("30th Celebration"))
        self.assertEqual(sync.norm_set("Ruby & Sapphire"), "ruby and sapphire")
        self.assertEqual(sync.norm_number("001/102"), sync.norm_number("1/102"))
        self.assertEqual(sync.norm_name("Charizard EX"), sync.norm_name("charizard ex"))
        self.assertEqual(sync.norm_name("Pikachu (Cosmos Holo)"), "pikachu")

    def test_match_by_number_and_name(self):
        prods = [self.product(1, "Absol", "96/95"), self.product(2, "Aqua Energy", "86/95"), self.product(3, "Booster Pack", None) | {"extendedData": []}]
        cards = [{"poketrace_id": "a", "name": "Absol", "card_number": "096/095"},
                 {"poketrace_id": "b", "name": "Aqua Energy", "card_number": "86/95"},
                 {"poketrace_id": "c", "name": "Ghost", "card_number": "1/1"}]
        matched, unmatched, ambiguous = sync.match_cards(cards, prods)
        self.assertEqual(matched, {"a": 1, "b": 2})
        self.assertEqual([c["poketrace_id"] for c in unmatched], ["c"])
        self.assertEqual(ambiguous, [])

    def test_ex_case_and_wrong_name_on_same_number(self):
        prods = [self.product(5, "Charizard ex", "54/165")]
        m, un, amb = sync.match_cards([{"poketrace_id": "a", "name": "Charizard EX", "card_number": "54/165"},
                                       {"poketrace_id": "b", "name": "Blastoise", "card_number": "54/165"}], prods)
        self.assertEqual(m, {"a": 5})
        self.assertEqual([c["poketrace_id"] for c in un], ["b"])      # same number, different card: never guessed

    def test_two_different_products_with_the_same_name_are_ambiguous(self):
        prods = [self.product(7, "Charizard", "4/102"), self.product(8, "Charizard", "4/102")]
        m, un, amb = sync.match_cards([{"poketrace_id": "a", "name": "Charizard", "card_number": "004/102"}], prods)
        self.assertEqual((m, un, [c["poketrace_id"] for c in amb]), ({}, [], ["a"]))

    def test_printings_of_one_product_share_the_id(self):
        prods = [self.product(9, "Pidgey", "16/102")]
        m, _, _ = sync.match_cards([{"poketrace_id": "n", "name": "Pidgey", "card_number": "16/102"},
                                    {"poketrace_id": "r", "name": "Pidgey", "card_number": "16/102"}], prods)
        self.assertEqual(m, {"n": 9, "r": 9})


class PricesTest(unittest.TestCase):
    ROW = {"tcg_product_id": 42, "sub_type": "Holofoil", "low_price": 1, "mid_price": 2.5, "high_price": 9, "market_price": 2.0,
           "price_date": date(2026, 12, 2), "is_own": 1}

    def test_no_table_means_no_price(self):
        cur = Cur(ready=False)
        self.assertIsNone(tcg_prices.card_headline(cur, "x"))
        cards = [{"poketrace_id": "x", "price": 5.0}]
        self.assertEqual(tcg_prices.overlay(cur, cards), cards)
        self.assertNotIn("price_source", cards[0])

    def test_headline(self):
        h = tcg_prices.card_headline(Cur(rows=[self.ROW, dict(self.ROW, sub_type="Reverse Holofoil", market_price=1.0)]), "x")
        self.assertEqual((h["market"], h["printing"], h["date"], h["source"]), (2.0, "Holofoil", "2026-12-02", "TCGplayer"))
        self.assertEqual(h["url"], "https://www.tcgplayer.com/product/42")
        self.assertEqual(len(h["printings"]), 2)

    def test_headline_none_when_no_rows(self):
        self.assertIsNone(tcg_prices.card_headline(Cur(rows=[]), "x"))

    def test_overlay_replaces_price_and_labels_the_source(self):
        cards = [{"poketrace_id": "a", "price": 5.0}, {"poketrace_id": "b", "price": 7.0}]
        out = tcg_prices.overlay(Cur(rows=[{"poketrace_id": "a", "market_price": 3.5}, {"poketrace_id": "a", "market_price": 99}]), cards)
        self.assertEqual((out[0]["price"], out[0]["price_source"]), (3.5, "TCGplayer Market"))   # first row = best printing
        self.assertEqual((out[1]["price"], out[1]["price_source"]), (7.0, "PokeTrace"))

    def test_value_column_is_fresh_only_and_prefers_own_printing(self):
        sql = tcg_prices.market_sql("c.product_id")
        self.assertIn("INTERVAL 3 DAY", sql)
        self.assertIn("REPLACE(mc.variant, '_', ' ')", sql)
        self.assertIn("pp.id = c.product_id", sql)


class TagTieBreakTest(unittest.TestCase):
    def test_plain_card_beats_error_print_but_never_guesses_between_two_plain(self):
        prods = [{"productId": 1, "name": "Charizard", "extendedData": [{"name": "Number", "value": "004/102"}]},
                 {"productId": 2, "name": "Charizard (Black Dot Error)", "extendedData": [{"name": "Number", "value": "004/102"}]}]
        card = {"poketrace_id": "a", "name": "Charizard", "card_number": "4/102"}
        m, un, amb = sync.match_cards([card], prods)
        self.assertEqual((m, amb), ({"a": 1}, []))
        prods.append({"productId": 3, "name": "Charizard", "extendedData": [{"name": "Number", "value": "004/102"}]})
        m, un, amb = sync.match_cards([card], prods)
        self.assertEqual((m, len(amb)), ({}, 1))
        tagged = {"poketrace_id": "b", "name": "Charizard (Black Dot Error)", "card_number": "4/102"}
        self.assertEqual(sync.match_cards([tagged], prods[:2])[0], {"b": 2})


if __name__ == "__main__":
    unittest.main()
