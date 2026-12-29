"""Scanner answer for a photo of a sealed box: service says 'sealed' -> product rows (fake database, no model, no OCR)."""
import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("BUYNDER_ML_URL", "off")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sealed_scan as ss  # noqa: E402
import scanner_ocr as so  # noqa: E402
from PIL import Image  # noqa: E402

ROWS = {
    111: {"id": 1, "tcgplayer_id": 111, "name": "Astral Radiance Booster Box", "family": "booster_box", "image_url": "u1", "price": 150.0, "sale_count": 40},
    222: {"id": 2, "tcgplayer_id": 222, "name": "Astral Radiance Elite Trainer Box", "family": "elite_trainer_box", "image_url": "u2", "price": None, "sale_count": 0},
}


class Cursor:
    def __init__(self, ready=True):
        self.ready, self.rows = ready, []

    def execute(self, sql, params=()):
        if not self.ready:
            raise RuntimeError("Table 'sealed_products' doesn't exist")
        self.rows = [ROWS[p] for p in params if p in ROWS]

    def fetchall(self):
        return self.rows


class Conn:
    def __init__(self, ready=True):
        self.ready = ready

    def cursor(self, dictionary=False):
        return Cursor(self.ready)

    def close(self):
        pass


IMG = Image.new("RGB", (40, 40), "white")


class AnswerTest(unittest.TestCase):
    def ml(self, a=0.80, b=0.70):
        return {"cards": [], "sealed": [{"tcgplayer_id": "111", "similarity": a}, {"tcgplayer_id": "222", "similarity": b}, {"tcgplayer_id": "999", "similarity": 0.5}]}

    def test_rows_in_order_unknown_ids_dropped(self):
        out = ss.answer(self.ml(), IMG, lambda: Conn(), text="")["sealed"]
        self.assertEqual([m["id"] for m in out["matches"]], [1, 2])
        self.assertEqual(out["best"], 1)                                  # clear gap, strong similarity
        self.assertIsNone(out["matches"][1]["price"])                     # no price stays None, never a guess
        self.assertTrue(out["matches"][1]["low_data"])

    def test_no_best_when_close(self):
        out = ss.answer(self.ml(0.80, 0.78), IMG, lambda: Conn(), text="")["sealed"]
        self.assertIsNone(out["best"])

    def test_text_breaks_a_close_tie(self):
        out = ss.answer(self.ml(0.80, 0.79), IMG, lambda: Conn(), text="ASTRAL RADIANCE ELITE TRAINER BOX")["sealed"]
        self.assertEqual(out["matches"][0]["id"], 2)

    def test_no_sealed_or_no_tables_means_no_answer(self):
        self.assertIsNone(ss.answer({"cards": []}, IMG, lambda: Conn(), text=""))
        self.assertIsNone(ss.answer(self.ml(), IMG, lambda: Conn(ready=False), text=""))
        self.assertIsNone(ss.answer(self.ml(), IMG, None, text=""))

    def test_scan_image_returns_sealed_before_cards(self):
        with mock.patch.object(so, "ml_identify", return_value=self.ml()), \
             mock.patch.object(so, "_scan_text", return_value={"_rows": []}), \
             mock.patch.object(ss, "read_text", return_value=""):
            out = so.scan_image(IMG, lambda *a, **k: [], lambda: Conn())
        self.assertIn("sealed", out)

    def test_scan_image_falls_back_to_cards_when_tables_missing(self):
        ml = dict(self.ml(), cards=[{"poketrace_id": "a", "similarity": 0.9}])
        with mock.patch.object(so, "ml_identify", return_value=ml), \
             mock.patch.object(so, "_scan_text", return_value={"_rows": []}), \
             mock.patch.object(so, "combine_with_ml", return_value={"how": "image"}), \
             mock.patch.object(ss, "read_text", return_value=""):
            out = so.scan_image(IMG, lambda *a, **k: [], lambda: Conn(ready=False), lambda ids: [])
        self.assertEqual(out, {"how": "image"})


if __name__ == "__main__":
    unittest.main()
