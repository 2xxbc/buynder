"""Slab labels and name rules in scanner_ocr (text in, answer out; no camera, no OCR engine)."""
import os
import sys
import unittest

os.environ.setdefault("BUYNDER_ML_URL", "off")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scanner_ocr as so  # noqa: E402

PSA10 = """2023 POKEMON PAL EN-PALDEA EVOLVED
125 CHARIZARD EX-FULL ART
OBSIDIAN FLAMES
GEM MT 10
61234567
PSA"""


class SlabTest(unittest.TestCase):
    def test_psa_label(self):
        s = so.slab_info(PSA10)
        self.assertEqual((s["company"], s["grade"], s["cert"], s["year"], s["sure"]), ("PSA", "10", "61234567", "2023", True))
        self.assertEqual(so.grade_key(s), "PSA_10")
        self.assertEqual(s["name_words"], ["CHARIZARD"])   # EX/FULL/ART are label words, kept out of the name
        self.assertEqual(s["number"], "125")

    def test_grade_without_company_is_not_sure(self):
        s = so.slab_info("CHARIZARD\nGEM MT 10\n")
        self.assertIsNotNone(s)
        self.assertEqual(s["grade"], "10")
        self.assertFalse(s["sure"])
        self.assertIsNone(so.grade_key(s))   # never preselect a grade that wasn't both read

    def test_company_without_grade_is_not_sure(self):
        s = so.slab_info("PSA\nCHARIZARD\n")
        self.assertFalse(s["sure"])
        self.assertIsNone(so.grade_key(s))

    def test_cgc_half_grade(self):
        s = so.slab_info("CGC\nPIKACHU\nPRISTINE 9.5\n")
        self.assertEqual(so.grade_key(s), "CGC_9_5")

    def test_normal_card_is_not_a_slab(self):
        self.assertIsNone(so.slab_info("Infernape\nBASIC\nHP 140\nStage 2"))
        self.assertIsNone(so.slab_info(""))

    def test_hp_and_attack_numbers_are_not_certs(self):
        s = so.slab_info("PSA 9\nMEWTWO\n#150\n 12345\n")
        self.assertIsNone(s["cert"])
        self.assertEqual(s["number"], "150")


class PsaPhotoLabelTest(unittest.TestCase):
    def test_gem_mt_with_the_ten_on_the_next_line_is_psa_10(self):
        """A real phone photo: the PSA logo is a hologram (no 'PSA' text) and the 10 sits under 'GEM MT'."""
        s = so.slab_info("2026 POKEMON CRI EN - #116\nMEGA GRENINJA ex GEM MT\nSPECIAL ILLUSTRATION RARE 10\n164951311\n")
        self.assertEqual((s["company"], s["grade"], s["cert"], s["number"]), ("PSA", "10", "164951311", "116"))
        self.assertTrue(s["sure"])
        self.assertEqual(so.grade_key(s), "PSA_10")

    def test_gem_mint_without_company_is_not_guessed(self):
        s = so.slab_info("2023 POKEMON PAL EN\nCHARIZARD EX GEM MINT\n12345678\n")
        self.assertIsNone(s["grade"])


class FlowTest(unittest.TestCase):
    def test_slab_scan_returns_grade_and_never_guesses(self):
        from unittest import mock
        from PIL import Image
        row = {"poketrace_id": "abc", "name": "Charizard ex", "number": "125/197"}
        queries = []

        def search(q):
            queries.append(q)
            return {"results": [row]}
        with mock.patch.object(so.pytesseract, "image_to_string", side_effect=lambda image, config="": PSA10):
            out = so.scan_image(Image.new("RGB", (300, 420), "white"), search)
        self.assertEqual(out["slab"]["grade_key"], "PSA_10")
        self.assertEqual(out["slab"]["cert"], "61234567")
        self.assertEqual(out["matches"], [row])

    def test_slab_label_unreadable_gives_error_not_guess(self):
        from unittest import mock
        from PIL import Image
        with mock.patch.object(so.pytesseract, "image_to_string", side_effect=lambda image, config="": "PSA 10"):
            out = so.scan_image(Image.new("RGB", (300, 420), "white"), lambda q: {"results": []})
        self.assertIn("error", out)
        self.assertEqual(out["slab"]["grade_key"], "PSA_10")


class PhotoNameTest(unittest.TestCase):
    def setUp(self):
        so.set_vocabulary(["Toxel", "Toxel (105)", "Mega Zygarde ex - 071", "Mega Zygarde ex", "Dark Bell", "Mew", "Mew ex"])

    def test_known_words_only(self):
        self.assertEqual(so._match_word("Toxel"), "toxel")
        self.assertEqual(so._match_word("Toxcl"), "toxel")          # one wrong letter is still read
        self.assertIsNone(so._match_word("Pokemon"))                # game text is never a name
        self.assertIsNone(so._match_word("qwertyuiop"))             # nothing close: no guess
        self.assertIsNone(so._match_word("Mex"))                    # short words must be exact

    def test_vocabulary_name_cleanup(self):
        self.assertIn("Mega Zygarde ex", so._VOCAB["names"])
        self.assertNotIn("Mega Zygarde ex - 071", so._VOCAB["names"])
        self.assertNotIn("Toxel (105)", so._VOCAB["names"])

    def test_photo_path_used_and_flags_confidence(self):
        from unittest import mock
        from PIL import Image
        row = {"poketrace_id": "t", "name": "Toxel"}
        data = {"text": ["BASIC", "Toxel", "HP"], "conf": ["90", "88", "80"], "left": [0, 50, 90], "block_num": [1, 1, 1],
                "par_num": [1, 1, 1], "line_num": [1, 1, 1]}

        def fake(img, config="", output_type=None):
            return data if output_type else ""
        with mock.patch.object(so.pytesseract, "image_to_data", side_effect=fake), \
             mock.patch.object(so.pytesseract, "image_to_string", return_value=""):
            out = so.scan_image(Image.new("RGB", (400, 560), "white"), lambda q: {"results": [row]}, lambda: None)
        self.assertEqual(out["detected_name"], "Toxel")
        self.assertEqual(out["matches"], [row])
        self.assertTrue(out["confident"])


class MlMergeTest(unittest.TestCase):
    ROWS = {"a": {"poketrace_id": "a", "name": "Toxel", "set_name": "Promo"},
            "b": {"poketrace_id": "b", "name": "Toxel", "set_name": "Base"},
            "c": {"poketrace_id": "c", "name": "Pikachu", "set_name": "X"}}

    def lookup(self, ids):
        return [self.ROWS[i] for i in ids if i in self.ROWS]

    def test_promo_and_regular_both_shown_and_no_false_best(self):
        ml = {"cards": [{"poketrace_id": "a", "similarity": 0.80}, {"poketrace_id": "b", "similarity": 0.79},
                        {"poketrace_id": "c", "similarity": 0.50}], "best": None}
        out = so.combine_with_ml({"detected_name": "Toxel", "confident": True}, ml, self.lookup, [])
        ids = [m["poketrace_id"] for m in out["matches"]]
        self.assertEqual(ids[:2], ["a", "b"])
        self.assertIsNone(out["best_match"])
        self.assertEqual(out["matches"][0]["match_score"], 80)

    def test_best_only_when_the_service_says_so_and_text_agrees(self):
        ml = {"cards": [{"poketrace_id": "c", "similarity": 0.90}, {"poketrace_id": "a", "similarity": 0.60}], "best": "c"}
        ok = so.combine_with_ml({"detected_name": "Pikachu", "confident": True}, ml, self.lookup, [])
        self.assertEqual(ok["best_match"], "c")
        clash = so.combine_with_ml({"detected_name": "Toxel", "confident": True}, ml, self.lookup, [])
        self.assertIsNone(clash["best_match"])          # the text read a different name: the person decides

    def test_blurry_photo_asks_for_a_retake(self):
        from unittest import mock
        from PIL import Image
        with mock.patch.object(so, "ml_identify", return_value={"blurry": True}):
            out = so.scan_image(Image.new("RGB", (300, 400), "white"), lambda q: {"results": []})
        self.assertTrue(out["blurry"])
        self.assertIn("too blurry", out["error"])

    def test_service_down_falls_back_to_text(self):
        from unittest import mock
        from PIL import Image
        with mock.patch.object(so, "ml_identify", return_value=None), \
             mock.patch.object(so.pytesseract, "image_to_string", side_effect=lambda *a, **k: "Infernape"):
            out = so.scan_image(Image.new("RGB", (300, 400), "white"), lambda q: {"results": [{"poketrace_id": "z", "name": "Infernape"}]})
        self.assertEqual(out["detected_name"], "Infernape")
        self.assertNotIn("best_match", out)

    def test_duplicates_odd_sets_and_filler(self):
        rows = {"m1": {"poketrace_id": "m1", "name": "Mew ex", "set_name": "30th", "card_number": "158"},
                "w1": {"poketrace_id": "w1", "name": "Mew ex", "set_name": "World Championship Decks", "card_number": "151"},
                "w2": {"poketrace_id": "w2", "name": "Mew ex", "set_name": "World Championship Decks", "card_number": "151"},
                "w3": {"poketrace_id": "w3", "name": "Mew ex", "set_name": "World Championship Decks", "card_number": "151"},
                "p": {"poketrace_id": "p", "name": "Pikachu", "set_name": "Base", "card_number": "58"},
                "j": {"poketrace_id": "j", "name": "Junk", "set_name": "Base", "card_number": "1"}}
        ml = {"cards": [{"poketrace_id": "w1", "similarity": 0.76}, {"poketrace_id": "w2", "similarity": 0.76},
                        {"poketrace_id": "w3", "similarity": 0.76}, {"poketrace_id": "m1", "similarity": 0.74},
                        {"poketrace_id": "p", "similarity": 0.70}, {"poketrace_id": "j", "similarity": 0.40}], "best": None}
        out = so.combine_with_ml({}, ml, lambda ids: [rows[i] for i in ids], [])
        ids = [m["poketrace_id"] for m in out["matches"]]
        self.assertEqual(ids[0], "m1")                    # the tournament-deck printing ranks below the normal card
        self.assertEqual(sum(1 for i in ids if i.startswith("w")), 1)   # three identical printings collapse to one
        self.assertNotIn("j", ids)                        # far-below filler is dropped once 3 cards are shown

    def test_unreliable_read_text_is_hidden_and_unsure_follows_the_match(self):
        rows = {"a": {"poketrace_id": "a", "name": "Pikachu", "set_name": "Base"},
                "b": {"poketrace_id": "b", "name": "Raichu", "set_name": "Base"}}
        lk = lambda ids: [rows[i] for i in ids]
        far = {"cards": [{"poketrace_id": "a", "similarity": 0.80}, {"poketrace_id": "b", "similarity": 0.55}], "best": None}
        near = {"cards": [{"poketrace_id": "a", "similarity": 0.80}, {"poketrace_id": "b", "similarity": 0.78}], "best": None}
        junk = so.combine_with_ml({"detected_name": "Nine", "confident": False}, far, lk, [])
        self.assertIsNone(junk["detected_name"])                 # no top card has that name: OCR garbage, not shown
        self.assertFalse(junk["unsure"])                         # a clear picture lead is not "not sure", whatever the OCR did
        real = so.combine_with_ml({"detected_name": "Pikachu", "confident": True}, far, lk, [])
        self.assertEqual(real["detected_name"], "Pikachu")
        self.assertTrue(so.combine_with_ml({"confident": True}, near, lk, [])["unsure"])   # two different cards close: unsure
        clear = dict(far, best="a")
        self.assertFalse(so.combine_with_ml({}, clear, lk, [])["unsure"])

    def test_colour_breaks_a_tie_between_printings(self):
        import os, tempfile
        from unittest import mock
        from PIL import Image
        rows = {"r": {"poketrace_id": "r", "name": "Mew - R/RGB", "set_name": "30th"},
                "b": {"poketrace_id": "b", "name": "Mew - B/RGB", "set_name": "30th"}}
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "cache", "poketrace"))
            def card(colour):                                                         # 60% coloured, 40% grey, like a card with a white border
                im = Image.new("RGB", (60, 80), (128, 128, 128))
                im.paste(Image.new("RGB", (60, 48), colour), (0, 0))
                return im
            card((200, 30, 30)).save(os.path.join(d, "cache", "poketrace", "r.img"), "PNG")
            card((30, 30, 200)).save(os.path.join(d, "cache", "poketrace", "b.img"), "PNG")
            photo = card((40, 40, 190)).resize((300, 400))                            # a blue card
            ml = {"cards": [{"poketrace_id": "r", "similarity": 0.80}, {"poketrace_id": "b", "similarity": 0.79}], "best": None}
            with mock.patch.dict(os.environ, {"BUYNDER_ML_DIR": d}):
                out = so.combine_with_ml({}, ml, lambda ids: [rows[i] for i in ids], [], photo)
        self.assertEqual(out["matches"][0]["poketrace_id"], "b")


if __name__ == "__main__":
    unittest.main()


class ServicePathTest(unittest.TestCase):
    """buynder-api runs with PATH=<venv>/bin only: reading must still find /usr/bin/tesseract."""

    def test_scan_with_service_path(self):
        import os, subprocess, sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = ("import scanner_ocr; from PIL import Image\n"
                "out = scanner_ocr.scan_image(Image.new('RGB', (600, 840), 'white'), lambda q: {'results': []})\n"
                "print('OK', isinstance(out, dict))")
        env = {"PATH": os.path.dirname(sys.executable), "PYTHONPATH": root}
        r = subprocess.run([sys.executable, "-c", code], cwd=root, env=env, capture_output=True, text=True)
        self.assertIn("OK True", r.stdout, r.stderr[-500:])
