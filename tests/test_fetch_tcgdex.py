"""Matching TCGdex cards to ours (set name + number + loose name). No network. Run: venv/bin/python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ml"))
import fetch_tcgdex as t  # noqa: E402


class MatchTest(unittest.TestCase):
    def test_number_key(self):
        self.assertEqual(t.number_key("173/167"), "173")
        self.assertEqual(t.number_key("001/102"), "1")
        self.assertEqual(t.number_key("TG01/TG30"), "TG1")
        self.assertEqual(t.number_key(" 058 "), "58")

    def test_names(self):
        self.assertTrue(t.names_agree("Charizard ex", "Charizard ex"))
        self.assertTrue(t.names_agree("Pikachu", "Pikachu V"))
        self.assertFalse(t.names_agree("Pikachu", "Raichu"))
        self.assertFalse(t.names_agree("", "Raichu"))

    def test_set_names(self):
        by = {t.norm("Base Set"): "base", t.norm("XY - Flashfire"): "flash", t.norm("EX Team Magma vs Team Aqua"): "magma"}
        self.assertEqual(t.find_set(by, "Base Set"), "base")
        self.assertEqual(t.find_set(by, "Flashfire"), "flash")
        self.assertEqual(t.find_set(by, "Team Magma vs Team Aqua"), "magma")
        self.assertIsNone(t.find_set(by, "Unknown Promos"))

    def test_ambiguous_set_is_not_guessed(self):
        by = {t.norm("XY - Evolutions"): 1, t.norm("Sun and Moon - Evolutions"): 2}
        self.assertIsNone(t.find_set(by, "Evolutions"))

    def test_plan_matches_by_number_and_name(self):
        by = {t.norm("Base Set"): {"1": [("pid1", "Alakazam"), ("pid1b", "Alakazam")], "2": [("pid2", "Blastoise")]}}
        pages = {t.API + "/sets": [{"id": "base1", "name": "Base Set"}, {"id": "x", "name": "Nothing Here"}],
                 t.API + "/sets/base1": {"cards": [{"localId": "1", "name": "Alakazam", "image": "https://i/1"},
                                                   {"localId": "2", "name": "Wrong Name", "image": "https://i/2"},
                                                   {"localId": "3", "name": "NoNumber", "image": "https://i/3"},
                                                   {"localId": "1", "name": "Alakazam"}]}}
        jobs, unmatched = t.plan(by, pages.get)
        self.assertEqual(jobs, [("https://i/1/low.webp", ["pid1", "pid1b"])])
        self.assertEqual(unmatched, ["Nothing Here"])


if __name__ == "__main__":
    unittest.main()
