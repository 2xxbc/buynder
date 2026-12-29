"""Box-text tie-break and the box-shot maker (no network, no model). Run: venv/bin/python -m unittest discover -s tests"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "."))
import sealed_text as t  # noqa: E402


class TextTest(unittest.TestCase):
    def test_score_counts_words(self):
        self.assertEqual(t.score("ASTRAL RADIANCE Booster Box", "Astral Radiance Booster Box"), 1.0)
        self.assertEqual(t.score("Astral Radiance", "Astral Radiance Booster Box"), 0.5)
        self.assertEqual(t.score("", "Astral Radiance Booster Box"), 0.0)

    def test_near_miss_and_skip_words(self):
        self.assertEqual(t.score("Astral Radlance Booster Box", "Astral Radiance Booster Box"), 1.0)
        self.assertEqual(t.meaningful("Pokémon TCG: The Delta Reign [Seel]"), ["delta", "reign"])

    def test_rerank_breaks_a_tie_but_not_a_big_gap(self):
        names = {"a": "Astral Radiance Booster Box", "b": "Astral Radiance Elite Trainer Box"}
        out = t.rerank([("b", 0.80), ("a", 0.79)], "Astral Radiance Booster Box", names)
        self.assertEqual(out[0][0], "a")
        far = t.rerank([("b", 0.95), ("a", 0.60)], "Astral Radiance Booster Box", names)
        self.assertEqual(far[0][0], "b")
        self.assertEqual(t.rerank([("b", 0.8)], "", names), [("b", 0.8)])
        # outside the window nothing moves, even with a perfect text match
        self.assertEqual(t.rerank([("b", 0.90), ("a", 0.80)], "Astral Radiance Booster Box", names, weight=0.5)[0][0], "b")


if __name__ == "__main__":
    unittest.main()
