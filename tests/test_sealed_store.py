"""Sealed product helpers (kind guess, PokeTrace and TCGCSV rows, saving). No database, no network."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with mock.patch("dotenv.load_dotenv"):
    import sealed_store as s
    import load_sealed


POKE = {"id": "01a0", "name": "Delta Reign Booster Box", "productType": "sealed", "productFamily": "booster_box",
        "set": {"slug": "me06-delta-reign", "name": "ME06: Delta Reign"}, "image": "https://img/x.webp",
        "refs": {"tcgplayerId": "712094"},
        "prices": {"ebay": {"UNOPENED": {"avg": 177.3, "avg7d": 189.7, "avg30d": 199.5, "saleCount": 260}},
                   "tcgplayer": {"UNOPENED": {"avg": 186.47, "avg7d": 192.5, "avg30d": 194.8, "saleCount": 8741}}}}


class Cur:
    def __init__(self):
        self.sql = []

    def execute(self, sql, args=()):
        self.sql.append((" ".join(sql.split()), args))

    def fetchone(self):
        return {"id": 7}


class SealedTest(unittest.TestCase):
    def test_family_guess(self):
        for name, fam in [("Delta Reign Booster Box Case", "booster_box_case"), ("Delta Reign Booster Box", "booster_box"),
                          ("Delta Reign Half Booster Box", "half_booster_box"), ("Delta Reign Elite Trainer Box", "elite_trainer_box"),
                          ("Delta Reign Booster Bundle", "booster_bundle"), ("Delta Reign Booster Pack", "booster_pack"),
                          ("Delta Reign 3 Pack Blister [Seel]", "blister"), ("Pikachu Tin", "tin"), ("Mystery Thing", "other"),
                          ("Delta Reign Booster Bundle Case", "booster_bundle_case"), ("XY Flashfire Collector Chest", "collection_box"),
                          ("POP Series 8 Pack", "booster_pack"), ("Pokemon TCG: Battle Academy 2022", "build_battle")]:
            self.assertEqual(s.family_of(name), fam, name)
        self.assertEqual(s.family_of("Whatever", "elite_trainer_box"), "elite_trainer_box")

    def test_poketrace_row_prefers_tcgplayer_price(self):
        row = s.row_from_poketrace(POKE)
        self.assertEqual((row["tcgplayer_id"], row["price"], row["price_source"], row["sale_count"]), (712094, 186.47, "tcgplayer", 8741))
        self.assertEqual((row["family"], row["set_slug"]), ("booster_box", "me06-delta-reign"))

    def test_poketrace_row_falls_back_to_ebay_then_none(self):
        ebay_only = dict(POKE, prices={"ebay": POKE["prices"]["ebay"]})
        self.assertEqual(s.row_from_poketrace(ebay_only)["price_source"], "ebay")
        row = s.row_from_poketrace(dict(POKE, prices={}))
        self.assertEqual((row["price"], row["price_source"]), (None, None))

    def test_no_tcgplayer_id_cannot_be_keyed(self):
        self.assertIsNone(s.row_from_poketrace(dict(POKE, refs={})))

    def test_is_sealed_card(self):
        self.assertTrue(s.is_sealed_card(POKE))
        self.assertFalse(s.is_sealed_card({"productType": "single"}))
        self.assertFalse(s.is_sealed_card({}))

    def test_tcgcsv_row(self):
        row = s.row_from_tcgcsv({"productId": 712097, "name": "Delta Reign Booster Bundle", "imageUrl": "u"}, {"marketPrice": 41.72}, "me06", "ME06")
        self.assertEqual((row["family"], row["price"], row["price_source"]), ("booster_bundle", 41.72, "tcgcsv"))
        none = s.row_from_tcgcsv({"productId": 1, "name": "Half Booster Box"}, None)
        self.assertEqual((none["price"], none["price_source"]), (None, None))

    def test_save_writes_product_and_history(self):
        cur = Cur()
        s.save(cur, s.row_from_poketrace(POKE))
        kinds = [q.split("(")[0].strip() for q, _ in cur.sql]
        self.assertTrue(kinds[0].startswith("INSERT INTO sealed_products"))
        self.assertTrue(any("INTO sealed_price_history" in q and "ON DUPLICATE KEY UPDATE" in q for q, _ in cur.sql))

    def test_tcgcsv_history_never_overwrites_poketrace(self):
        cur = Cur()
        s.save(cur, s.row_from_tcgcsv({"productId": 5, "name": "Booster Box"}, {"marketPrice": 10}))
        self.assertTrue(any("INSERT IGNORE INTO sealed_price_history" in q for q, _ in cur.sql))

    def test_no_price_saves_no_history(self):
        cur = Cur()
        s.save(cur, s.row_from_poketrace(dict(POKE, prices={})))
        self.assertFalse(any("sealed_price_history" in q for q, _ in cur.sql))

    def test_tcgcsv_product_filter(self):
        card = {"name": "Pikachu", "extendedData": [{"name": "Number", "value": "025/102"}]}
        self.assertFalse(load_sealed.is_sealed_product(card))
        self.assertTrue(load_sealed.is_sealed_product({"name": "Delta Reign Booster Box", "extendedData": [{"name": "CardText"}]}))
        self.assertFalse(load_sealed.is_sealed_product({"name": "Pikachu Code Card", "extendedData": []}))
        self.assertFalse(load_sealed.is_sealed_product({"name": "Fire Energy (#29 Cinderace Stamped)", "extendedData": []}))


class SealedPictureTest(unittest.TestCase):
    def test_big_picture(self):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ml"))
        import fetch_sealed_references as f
        self.assertEqual(f.big_picture("https://tcgplayer-cdn.tcgplayer.com/product/712094_200w.jpg"),
                         "https://tcgplayer-cdn.tcgplayer.com/product/712094_400w.jpg")
        self.assertEqual(f.big_picture(None), "")


if __name__ == "__main__":
    unittest.main()
