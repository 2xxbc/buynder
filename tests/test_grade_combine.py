"""grade_combine.py: measurements from two photos -> estimated grade, range, confidence, sub-scores in plain words."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import grade_combine as gc  # noqa: E402


def photo(lr=(50, 50), tb=(50, 50), edge=0.005, corner=0.02, surface=0.0):
    return {"centering": {"lr": lr, "tb": tb, "widths": {}},
            "edges": {k: {"share": edge, "spots": []} for k in ("top", "bottom", "left", "right")},
            "corners": {k: {"share": corner} for k in ("top left", "top right", "bottom left", "bottom right")},
            "surface": {"share": surface, "area": 100000, "spots": []}}


class CombineTest(unittest.TestCase):
    def test_clean_card_is_a_high_grade_with_a_range(self):
        r = gc.combine(photo(), photo())
        self.assertTrue(r["ok"])
        self.assertEqual(r["grade"], 10)
        self.assertLessEqual(r["range"][0], 10)
        self.assertEqual(r["range"][1], 10)
        self.assertIn(r["confidence"], ("high", "medium"))     # a back is never "high": its printed art hides scratches
        self.assertEqual(r["condition"], "NM")
        self.assertIn("not an official grade", r["disclaimer"])
        self.assertIn("not affiliated with PSA", r["disclaimer"])

    def test_worst_part_limits_the_grade(self):
        r = gc.combine(photo(lr=(70, 30)), photo())
        self.assertLessEqual(r["grade"], 8)
        self.assertLess(r["subscores"]["centering"]["score"], 9)

    def test_centering_limits(self):
        self.assertEqual(gc._score(55, gc.FRONT_CENTERING), 10)
        self.assertEqual(gc._score(60, gc.FRONT_CENTERING), 9)
        self.assertEqual(gc._score(70, gc.FRONT_CENTERING), 7)
        self.assertGreater(gc._score(60, gc.FRONT_CENTERING), gc._score(75, gc.FRONT_CENTERING))
        self.assertEqual(gc._score(75, gc.BACK_CENTERING), 10)
        self.assertEqual(gc._score(90, gc.BACK_CENTERING), 9)

    def test_whitened_edges_and_corners_lower_the_grade_and_say_where(self):
        worn = photo()                                   # wear in one or two places, not the same on all four (that reads as a measuring problem)
        worn["edges"]["left"]["share"] = 0.3
        worn["edges"]["top"]["share"] = 0.12
        worn["corners"]["top left"]["share"] = 0.8
        worn["corners"]["bottom right"]["share"] = 0.6
        r = gc.combine(photo(), worn)
        self.assertLess(r["subscores"]["edges"]["score"], 7)
        self.assertLess(r["subscores"]["corners"]["score"], 7)
        self.assertIn("back", r["subscores"]["edges"]["text"])
        self.assertLessEqual(r["grade"], 6)
        self.assertIn(r["condition"], ("LP", "MP"))

    def test_scratches_on_the_back_lower_the_surface_score(self):
        back = photo(surface=0.01)
        back["surface"]["spots"] = [(300, 400)]                      # (a reading with nothing marked on the photo is not counted: see UnmarkedWearTest)
        r = gc.combine(photo(), back)
        self.assertLess(r["subscores"]["surface"]["score"], 8)
        self.assertIn("Thin light lines", r["subscores"]["surface"]["text"])

    def test_missing_back_gives_low_confidence_and_asks_for_it(self):
        r = gc.combine(photo(), None)
        self.assertEqual(r["confidence"], "low")
        self.assertTrue(any("back" in a for a in r["asks"]))
        self.assertGreater(r["range"][1] - r["range"][0], 1)

    def test_unmeasurable_centering_is_not_invented(self):
        f = photo(lr=None, tb=None)
        b = photo(lr=None, tb=None)
        r = gc.combine(f, b)
        self.assertIsNone(r["subscores"]["centering"]["score"])
        self.assertIn("could not be measured", r["subscores"]["centering"]["text"])
        self.assertNotEqual(r["confidence"], "high")

    def test_nothing_measured_is_an_error_not_a_grade(self):
        empty = {"centering": {}, "edges": {}, "corners": {}, "surface": {"share": None}}
        r = gc.combine(empty, empty)
        self.assertFalse(r["ok"])
        self.assertNotIn("grade", r)

    def test_range_always_has_two_different_ends_inside_1_to_10(self):
        for e in (0.0, 0.05, 0.12, 0.3, 0.9):
            r = gc.combine(photo(edge=e, corner=e), photo(edge=e, corner=e))
            lo, hi = r["range"]
            self.assertTrue(1 <= lo <= hi <= 10)
            self.assertTrue(lo <= r["grade"] <= hi or abs(r["grade"] - lo) <= 1)

    def test_condition_guess(self):
        self.assertEqual([gc.condition_of(x) for x in (9.5, 7, 5, 3, 1)], ["NM", "LP", "MP", "HP", "DMG"])


class HiddenByGlareTest(unittest.TestCase):
    def hidden_edge_photo(self, worn_elsewhere=False):
        p = photo(edge=0.0, corner=0.7 if worn_elsewhere else 0.0)
        p["edges"]["top"] = {"share": None, "spots": [], "hidden": 0.6}
        return p

    def test_a_hidden_part_is_never_clean_and_is_named(self):
        r = gc.combine(self.hidden_edge_photo(), photo())
        self.assertIn("hidden by a bright spot", r["subscores"]["edges"]["text"])
        self.assertLessEqual(r["subscores"]["edges"]["score"], gc.HIDDEN_CAP["edges"])
        self.assertLess(r["grade"], 10)
        self.assertNotEqual(r["confidence"], "high")

    def test_hiding_part_of_the_card_widens_the_range(self):
        clean = gc.combine(photo(), photo())
        hid = gc.combine(self.hidden_edge_photo(), photo())
        self.assertGreater(hid["range"][1] - hid["range"][0], clean["range"][1] - clean["range"][0])

    def test_a_worn_card_does_not_grade_better_because_a_spot_hides_a_part(self):
        worn = gc.combine(photo(corner=0.7), photo(corner=0.7))
        worn_hidden = photo(corner=0.7)
        worn_hidden["edges"]["top"] = {"share": None, "spots": [], "hidden": 0.6}
        r = gc.combine(worn_hidden, photo(corner=0.7))
        self.assertLessEqual(r["grade"], worn["grade"])
        self.assertLessEqual(r["subscores"]["edges"]["score"], r["subscores"]["corners"]["score"])

    def test_the_text_says_flash_is_fine_but_a_spot_hides_what_is_under_it(self):
        r = gc.combine(self.hidden_edge_photo(), photo())
        self.assertTrue(any("flash" in a.lower() for a in r.get("asks", [])))


class TiltTest(unittest.TestCase):
    def tilted(self, deg, **kw):
        p = photo(**kw)
        p["leveled"], p["tilt"] = True, deg
        return p

    def test_a_flat_or_barely_tilted_photo_changes_nothing(self):
        flat = gc.combine(photo(), photo())
        slight = gc.combine(self.tilted(4), photo())
        self.assertEqual((flat["grade"], flat["range"], flat["confidence"]), (slight["grade"], slight["range"], slight["confidence"]))
        self.assertFalse(any("leveled" in a for a in slight["asks"]))

    def test_more_tilt_widens_the_range_and_lowers_confidence(self):
        widths = []
        for deg in (0, 8, 12, 18):
            r = gc.combine(self.tilted(deg), photo())
            widths.append(r["range"][1] - r["range"][0])
        self.assertEqual(widths, sorted(widths))
        self.assertGreater(widths[-1], widths[0])
        self.assertEqual(gc.combine(self.tilted(18), photo())["confidence"], "low")

    def test_a_tilted_photo_never_makes_a_card_look_cleaner(self):
        """Wear that the far-side blur may hide: scores are capped, so a flat-clean card is not 10 just because it was tilted."""
        flat = gc.combine(photo(), photo())
        tilted = gc.combine(self.tilted(12), photo())
        self.assertLessEqual(tilted["grade"], flat["grade"])
        self.assertLessEqual(tilted["subscores"]["edges"]["score"], 7)
        self.assertLessEqual(gc.combine(self.tilted(16), photo())["subscores"]["edges"]["score"], 6)

    def test_worn_stays_worn_when_tilted(self):
        worn_flat = gc.combine(photo(edge=0.2, corner=0.7), photo())
        worn_tilt = gc.combine(self.tilted(14, edge=0.2, corner=0.7), photo())
        self.assertLessEqual(worn_tilt["grade"], worn_flat["grade"])

    def test_the_text_says_the_photo_was_tilted_and_why_the_range_is_wider(self):
        r = gc.combine(self.tilted(14), photo())
        self.assertTrue(any("tilted" in a and "wider" in a for a in r["asks"]))

    def far(self, deg, blurred, **kw):
        p = self.tilted(deg, **kw)
        p["far_blur"] = {"ratio": 3.0 if blurred else 1.0, "far": 6.0 if blurred else 2.0, "near": 2.0, "blurred": blurred}
        return p

    def test_a_far_edge_measured_sharp_is_not_marked_down(self):
        """Measured, not assumed: when the far outer edge is as crisp as the near one, nothing is hidden by blur, so a 13 degree photo is graded like a flat one."""
        flat = gc.combine(photo(), photo())
        sharp = gc.combine(self.far(13, False), self.far(11, False))
        self.assertEqual(sharp["grade"], flat["grade"])
        self.assertLessEqual(sharp["range"][1] - sharp["range"][0], flat["range"][1] - flat["range"][0] + 1)
        self.assertTrue(any("as sharp" in a for a in sharp["asks"]))

    def test_a_far_edge_measured_soft_is_marked_down(self):
        flat = gc.combine(photo(), photo())
        soft = gc.combine(self.far(13, True), photo())
        self.assertLess(soft["grade"], flat["grade"])
        self.assertLessEqual(soft["subscores"]["edges"]["score"], 7)
        self.assertTrue(any("softer" in a for a in soft["asks"]))

    def test_the_leveled_flag_does_not_change_the_grade(self):
        """The same photo gives the same answer with Level it for me on or off (it only changes what is shown)."""
        a, b = self.far(13, False), self.far(13, False)
        b.pop("leveled")
        self.assertEqual(gc.combine(a, photo())["grade"], gc.combine(b, photo())["grade"])
        self.assertEqual(gc.combine(a, photo())["range"], gc.combine(b, photo())["range"])
        u, v = self.tilted(12), self.tilted(12)
        v.pop("leveled")
        self.assertEqual(gc.combine(u, photo())["range"], gc.combine(v, photo())["range"])


def unread(photo_):
    """A photo whose corners and edges could not be read at all (foil, silver or full art)."""
    for k, v in photo_["edges"].items():
        photo_["edges"][k] = {"share": None, "spots": [], "unreadable": True}
    for k in photo_["corners"]:
        photo_["corners"][k] = {"share": None, "unreadable": True}
    return photo_


class UnreadNeverTopGradeTest(unittest.TestCase):
    def test_corners_and_edges_not_read_on_either_photo_never_print_a_top_grade(self):
        r = gc.combine(unread(photo()), unread(photo()))
        self.assertLessEqual(r["grade"], 8)
        self.assertLessEqual(r["subscores"]["corners"]["score"], gc.HIDDEN_CAP["corners"])
        self.assertLessEqual(r["subscores"]["edges"]["score"], gc.HIDDEN_CAP["edges"])
        self.assertLess(r["range"][0], r["grade"])


class CappedAndUncheckedWords(unittest.TestCase):
    def test_a_score_held_at_the_cap_says_it_is_not_wear(self):
        f = photo(edge=0.0)
        for v in f["edges"].values():
            v.update(share=None, unreadable=True)                  # a foil front: no border to compare with
        r = gc.combine(f, photo(edge=0.0))
        e = r["subscores"]["edges"]
        self.assertEqual(e["score"], 8)
        self.assertEqual(e["cap_note"], "8 is the most we give when part of it could not be checked. We did not find wear.")
        self.assertEqual(r["unchecked"], {"front": ["edges"], "back": []})
        self.assertNotIn("clean", e)

    def test_real_wear_has_no_cap_note(self):
        b = photo(edge=0.0)
        b["edges"]["left"].update(share=0.3, spots=[200])
        r = gc.combine(photo(edge=0.0), b)
        self.assertNotIn("cap_note", r["subscores"]["edges"])
        self.assertEqual(r["unchecked"], {"front": [], "back": []})

    def test_a_reading_with_nothing_to_point_at_is_not_called_no_wear(self):
        r = gc.combine(photo(edge=0.0), photo(edge=0.03))
        self.assertNotIn("did not find wear", r["subscores"]["edges"].get("cap_note", ""))

    def test_a_side_without_centering_is_listed(self):
        r = gc.combine(photo(lr=None, tb=None), photo())
        self.assertEqual(r["unchecked"]["front"], ["centering"])


class WhyNotCheckedWords(unittest.TestCase):
    def foil(self, side):
        for group in ("corners", "edges"):
            for v in side[group].values():
                v.update(share=None, unreadable=True)
        return side

    def test_each_part_is_named_once_and_a_missing_border_is_not_called_a_bright_spot(self):
        r = gc.combine(self.foil(photo(edge=0.0)), photo(edge=0.0))
        text = " ".join(r["asks"])
        self.assertNotIn("bright spot", text)
        self.assertIn("Not checked: front corners and front edges. There is no plain printed border to compare with", text)
        self.assertEqual(text.count("front corners"), 1)
        self.assertEqual(text.count("front edges"), 1)
        self.assertEqual(r["subscores"]["corners"]["hidden"], ["front corners"])
        self.assertNotIn("why", r["subscores"]["corners"])

    def test_a_real_bright_spot_is_still_called_one(self):
        f = photo(edge=0.0)
        f["corners"]["top left"].update(share=None, hidden=0.8)
        text = " ".join(gc.combine(f, photo(edge=0.0))["asks"])
        self.assertIn("A bright spot hid part of the card (front top left)", text)
        self.assertNotIn("no plain printed border", text)

    def test_both_reasons_are_told_apart(self):
        b = photo(edge=0.0)
        b["corners"]["top left"].update(share=None, hidden=0.8)
        text = " ".join(gc.combine(self.foil(photo(edge=0.0)), b)["asks"])
        self.assertIn("A bright spot hid part of the card (back top left)", text)
        self.assertIn("Not checked: front corners and front edges.", text)

    def test_a_front_with_no_flat_area_is_not_called_a_bright_spot(self):
        f = photo(edge=0.0)
        f["surface"].update(share=None, hidden=1.0, noflat=True)
        r = gc.combine(f, photo(edge=0.0))
        self.assertNotIn("bright spot", " ".join(r["asks"]) + r["subscores"]["surface"]["text"])
        self.assertIn("Not checked: front surface.", " ".join(r["asks"]))


class SurfaceAdviceAgrees(unittest.TestCase):
    """Refusals, tips and step text give the same advice: a surface that differs in colour from the card's border."""

    def test_no_text_asks_for_a_dark_surface_whatever_the_card(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("ml/grading.py", "grade_combine.py", "frontend/src/components/GradeCheck.jsx", "frontend/src/pages/Scanner.jsx"):
            with open(os.path.join(root, name), encoding="utf-8") as fh:
                text = fh.read()
            for old in ("plain dark surface", "plain, dark, flat surface", "white or light grey paper works best), and photograph", "lighter or darker than the card"):
                self.assertNotIn(old, text, f"{name}: {old}")
            self.assertIn("differs in colour from the card", text, name)


if __name__ == "__main__":
    unittest.main()


class NotCheckedTest(unittest.TestCase):
    def test_same_strong_wear_on_all_four_corners_is_not_counted(self):
        r = gc.combine(photo(), photo(corner=0.45))
        self.assertGreaterEqual(r["subscores"]["corners"]["score"] or 0, 8)
        self.assertIn("more likely the table", r["subscores"]["corners"]["text"])

    def test_unreadable_front_border_is_not_checked_and_widens_the_range(self):
        f = photo()
        for k in f["corners"]:
            f["corners"][k] = {"share": None, "unreadable": True}
        for k in f["edges"]:
            f["edges"][k] = {"share": None, "spots": [], "unreadable": True}
        r = gc.combine(f, photo())
        self.assertIn("Not checked", r["subscores"]["corners"]["text"] + r["subscores"]["edges"]["text"])
        clean = gc.combine(photo(), photo())
        self.assertGreaterEqual(r["range"][1] - r["range"][0], clean["range"][1] - clean["range"][0])
        self.assertNotEqual(r["confidence"], "high")

    def test_real_wear_on_the_front_still_counts(self):
        f = photo()
        f["corners"]["top left"]["share"] = 0.9
        f["corners"]["bottom left"]["share"] = 0.8
        f["edges"]["left"]["share"] = 0.35
        r = gc.combine(f, photo())
        self.assertLessEqual(r["grade"], 6)

    def test_a_wrecked_front_with_all_four_corners_bad_is_not_waved_through(self):
        f = photo()
        for k, v in zip(f["corners"], (0.64, 0.99, 1.0, 0.9)):
            f["corners"][k]["share"] = v
        r = gc.combine(f, photo())
        self.assertLessEqual(r["grade"], 4)


class CenteringLinesTest(unittest.TestCase):
    SIZE = [710, 960]
    GOOD = {"outer": {"left": 40, "top": 40, "right": 670, "bottom": 920}, "inner": {"left": 62, "top": 64, "right": 648, "bottom": 896}}

    def lines(self, **inner):
        d = {"outer": dict(self.GOOD["outer"]), "inner": dict(self.GOOD["inner"])}
        d["inner"].update(inner)
        return d

    def test_even_borders_read_50_50(self):
        c = gc.centering_from_lines(self.GOOD, self.SIZE)
        self.assertEqual(c["lr"], [50, 50])
        self.assertEqual(c["tb"], [50, 50])
        self.assertTrue(c["by_user"])

    def test_off_centre_lines_change_the_numbers_and_the_score(self):
        c = gc.centering_from_lines(self.lines(left=48), self.SIZE)       # left border 8 px, right 22 px
        self.assertEqual(c["lr"], [27, 73])
        ph = photo()
        ph["centering"] = c
        r = gc.combine(ph, photo())
        self.assertLessEqual(r["subscores"]["centering"]["score"], 6)
        self.assertIn("Centering set by you", r["subscores"]["centering"]["text"])

    def test_bad_numbers_are_refused(self):
        bad = [self.lines(left=float("nan")), self.lines(left=30), self.lines(right=30), self.lines(left=700, right=720),
               self.lines(top=900, bottom=100), self.lines(left=300), "nope", None, {"outer": {}, "inner": {}},
               {"outer": {"left": 0, "top": 0, "right": 10, "bottom": 10}, "inner": self.GOOD["inner"]},
               {"outer": {"left": -5, "top": 40, "right": 670, "bottom": 920}, "inner": self.GOOD["inner"]},
               {"outer": {"left": 40, "top": 40, "right": 9999, "bottom": 920}, "inner": self.GOOD["inner"]}]
        for lines in bad:
            with self.assertRaises(ValueError, msg=str(lines)):
                gc.centering_from_lines(lines, self.SIZE)
        with self.assertRaises(ValueError):
            gc.centering_from_lines(self.GOOD, [float("inf"), 960])
        with self.assertRaises(ValueError):
            gc.centering_from_lines(self.GOOD, None)

    def test_lines_change_centering_only(self):
        ph = photo(edge=0.2, corner=0.5)
        before = gc.combine(ph, photo())
        after = gc.combine(gc.apply_lines(ph, self.GOOD, self.SIZE), photo())
        self.assertEqual(before["subscores"]["edges"]["score"], after["subscores"]["edges"]["score"])
        self.assertEqual(before["subscores"]["corners"]["score"], after["subscores"]["corners"]["score"])

    def test_no_border_card_is_not_counted(self):
        ph = photo()
        r = gc.combine(gc.apply_lines(ph, {"none": True}, self.SIZE), None)
        self.assertIsNone(r["subscores"]["centering"]["score"])
        self.assertIn("no border", r["subscores"]["centering"]["text"])


class FrontCenteringNotCheckedTest(unittest.TestCase):
    def test_a_front_whose_border_could_not_be_read_never_gets_a_top_centering_score(self):
        front = photo()
        front["centering"] = {"lr": None, "tb": None, "widths": {}}
        r = gc.combine(front, photo())
        self.assertLessEqual(r["subscores"]["centering"]["score"], gc.HIDDEN_CAP["centering"])
        self.assertIn("Front centering was not checked", r["subscores"]["centering"]["text"])
        self.assertEqual(gc.combine(photo(), photo())["subscores"]["centering"]["score"], 10)


class UnmarkedWearTest(unittest.TestCase):
    """Every point taken off must have a spot the person can see on the photo. A low reading with nothing marked is "not checked", never a deduction."""

    def worn_edges(self, spots):
        back = photo()
        back["edges"]["left"] = {"share": 0.30, "spots": spots}
        return gc.combine(photo(), back)

    def test_edge_wear_with_a_marked_spot_counts(self):
        r = self.worn_edges([300])
        self.assertLess(r["subscores"]["edges"]["score"], 7)

    def test_edge_wear_with_nothing_marked_is_not_checked(self):
        r = self.worn_edges([])
        self.assertLessEqual(r["subscores"]["edges"]["score"], gc.HIDDEN_CAP["edges"])     # not checked = never a top score, and never a made-up deduction
        self.assertGreaterEqual(r["subscores"]["edges"]["score"], 8)
        self.assertIn("no spot on the photo", r["subscores"]["edges"]["text"])
        self.assertGreaterEqual(r["grade"], 8)                       # (not a heavily-played grade for something nobody can point at)

    def test_faint_lines_with_nothing_marked_are_not_counted_against_the_surface(self):
        r = gc.combine(photo(), photo(surface=0.01))                 # spots == []
        self.assertLessEqual(r["subscores"]["surface"]["score"], gc.HIDDEN_CAP["surface"])
        self.assertGreaterEqual(r["subscores"]["surface"]["score"], 8)
        self.assertIn("no spot on the photo", r["subscores"]["surface"]["text"])

    def test_a_corner_that_costs_points_is_circled_by_the_same_rule(self):
        self.assertEqual(gc.CORNER_MARK_SHARE, gc.CORNER_STEPS[0][0])   # the circle threshold is the first score step


class OneDirectionCenteringTest(unittest.TestCase):
    def test_one_direction_on_one_side_is_never_a_top_centering_score(self):
        front = photo(lr=(51, 49), tb=None)
        back = photo(lr=None, tb=None)
        r = gc.combine(front, back)
        self.assertLessEqual(r["subscores"]["centering"]["score"], 9)
        self.assertIn("Only front left/right could be measured", r["subscores"]["centering"]["text"])

    def test_both_directions_on_one_side_can_still_score_ten(self):
        front = photo(lr=(51, 49), tb=None)
        back = photo(lr=(53, 47), tb=(47, 53))
        r = gc.combine(front, back)
        self.assertEqual(r["subscores"]["centering"]["score"], 10)
        self.assertIn("front was only half measured", r["subscores"]["centering"]["text"])


def worn_back(corners=(0.4, 0.4, 0.0, 0.5), edges=(0.05, 0.02, 0.2, 0.2), paper=True, surface=0.0):
    """A back whose frame was measured as paper-white (ml/grading._paper_white): shares per corner and per edge."""
    b = photo(surface=surface)
    b["corners"] = {k: {"share": s, "paper": paper} for k, s in zip(("top left", "top right", "bottom left", "bottom right"), corners)}
    b["edges"] = {k: {"share": s, "spots": [100] if s > 0.1 else [], "paper": paper} for k, s in zip(("top", "bottom", "left", "right"), edges)}
    return b


class HeavyWearTest(unittest.TestCase):
    """Bare paper on two or more corners or edges keeps a card at 3 or lower (our own rule; owner photos: heavily damaged backs have 2 to 4, clean backs none)."""

    def test_two_peeled_corners_cap_the_card_at_three_even_with_good_centering(self):
        r = gc.combine(photo(), worn_back(corners=(0.4, 0.4, 0.0, 0.0), edges=(0, 0, 0, 0)))
        self.assertLessEqual(r["subscores"]["corners"]["score"], 3)
        self.assertLessEqual(r["grade"], 3)
        self.assertTrue(any("Heavy wear" in a for a in r["asks"]))

    def test_the_limit_is_two_parts(self):
        one = gc.combine(photo(), worn_back(corners=(0.4, 0.0, 0.0, 0.0), edges=(0, 0, 0, 0)))
        two = gc.combine(photo(), worn_back(corners=(0.4, 0.16, 0.0, 0.0), edges=(0, 0, 0, 0)))
        self.assertFalse(any("Heavy wear" in a for a in one["asks"]))
        self.assertTrue(any("Heavy wear" in a for a in two["asks"]))
        below = gc.combine(photo(), worn_back(corners=(0.4, 0.14, 0.0, 0.0), edges=(0, 0, 0, 0)))
        self.assertFalse(any("Heavy wear" in a for a in below["asks"]))

    def test_two_peeled_edges_cap_the_card_at_three(self):
        r = gc.combine(photo(), worn_back(corners=(0, 0, 0, 0), edges=(0.0, 0.0, 0.13, 0.13)))
        self.assertLessEqual(r["subscores"]["edges"]["score"], 3)
        self.assertLessEqual(r["grade"], 3)

    def test_ordinary_wear_without_paper_does_not_trigger_the_rule(self):
        r = gc.combine(photo(), worn_back(corners=(0.4, 0.4, 0.4, 0.4), edges=(0.2, 0.2, 0.2, 0.2), paper=False))
        self.assertFalse(any("Heavy wear" in a for a in r["asks"]))

    def test_a_clean_card_is_not_touched(self):
        r = gc.combine(photo(), worn_back(corners=(0, 0, 0, 0), edges=(0, 0, 0, 0)))
        self.assertGreaterEqual(r["grade"], 9)


class SuspectedCreaseTest(unittest.TestCase):
    """Many thin lines on the back's plain area: creases are only suspected, so the range reaches lower and says why (a crease cannot be measured)."""

    @staticmethod
    def back_with(share):
        b = photo(surface=share)
        b["surface"]["spots"] = [(100, 100)]
        return b

    def share_for(self, score):
        return next(sh for sh in (x / 1000 for x in range(0, 200)) if gc._score(sh, gc.BACK_SURFACE_STEPS, 2) == score)

    def test_at_the_limit_the_range_widens_downward_and_says_why(self):
        sh = self.share_for(5)
        r = gc.combine(photo(), self.back_with(sh))
        base = gc.combine(photo(), self.back_with(0.0))
        self.assertTrue(any("creases" in a for a in r["asks"]))
        self.assertLessEqual(r["range"][0], max(1, gc.combine(photo(), self.back_with(0.0))["range"][0]))
        self.assertFalse(any("creases" in a for a in base["asks"]))

    def test_above_the_limit_it_is_not_suspected(self):
        sh = self.share_for(7)
        r = gc.combine(photo(), self.back_with(sh))
        self.assertFalse(any("creases" in a for a in r["asks"]))

    def test_the_widening_is_two_points_at_most_and_never_raises_the_grade(self):
        sh = self.share_for(5)
        r = gc.combine(photo(), self.back_with(sh))
        self.assertGreaterEqual(r["range"][0], 1)
        self.assertLessEqual(r["range"][0], r["grade"])


class CreaseHeadlineDataTest(unittest.TestCase):
    """A suspected crease is reported as data: the grade with and without it, so the page can show no single grade (and a later save keeps the flag)."""

    def test_the_flag_carries_both_grades(self):
        sh = next(x / 1000 for x in range(0, 200) if gc._score(x / 1000, gc.BACK_SURFACE_STEPS, 2) == 5)
        b = photo(surface=sh)
        b["surface"]["spots"] = [(100, 100)]
        r = gc.combine(photo(), b)
        self.assertTrue(r["crease"]["suspected"])
        self.assertEqual(r["crease"]["without"], r["grade"])
        self.assertEqual(r["crease"]["with"], gc.CREASE_GRADE)
        self.assertLess(r["range"][0], r["crease"]["range_without"][0])

    def test_no_flag_on_a_clean_card(self):
        self.assertIsNone(gc.combine(photo(), photo())["crease"])


def rim_back(rims):
    b = photo()
    for (name, v), r in zip(b["corners"].items(), rims):
        v["rim"] = r
    return b


class WhiteCornerCurveTest(unittest.TestCase):
    """White along the rounded curve of the back's corners (ml/grading.corner_rim): three or more corners count, one alone (table light) never does."""

    def test_three_white_corners_cap_the_corners_and_say_so(self):
        r = gc.combine(photo(), rim_back([0.43, 0.97, 1.0, 0.0]))
        self.assertEqual(r["subscores"]["corners"]["score"], gc.RIM_CAP)
        self.assertIn("Whitening along the rounded curve", r["subscores"]["corners"]["text"])
        self.assertNotIn("sharp and clean", r["subscores"]["corners"]["text"])

    def test_two_corners_do_not_count(self):
        r = gc.combine(photo(), rim_back([0.9, 0.9, 0.0, 0.1]))
        self.assertGreaterEqual(r["subscores"]["corners"]["score"], 9)

    def test_one_corner_never_counts(self):
        r = gc.combine(photo(), rim_back([0.82, 0.0, 0.0, 0.0]))
        self.assertGreaterEqual(r["subscores"]["corners"]["score"], 9)

    def test_the_limit_is_forty_percent(self):
        hit = gc.combine(photo(), rim_back([0.40, 0.40, 0.40, 0.0]))
        miss = gc.combine(photo(), rim_back([0.39, 0.39, 0.39, 0.0]))
        self.assertEqual(hit["subscores"]["corners"]["score"], gc.RIM_CAP)
        self.assertGreaterEqual(miss["subscores"]["corners"]["score"], 9)

    def test_corners_not_judged_on_a_light_table_say_so(self):
        r = gc.combine(photo(), rim_back([None, None, None, None]))
        self.assertIn("could not be judged on this light table", r["subscores"]["corners"]["text"])
        self.assertGreaterEqual(r["subscores"]["corners"]["score"], 9)


class SharpenedBackCombineTest(unittest.TestCase):
    """fix/grade-sharpened-low: a back measured on a softened copy says so, has a wider range and is never 'high' confidence; a front with no flat area is not 'under a bright spot' when the back was softened."""

    def test_a_softened_back_widens_the_range_and_says_so(self):
        good = gc.combine(photo(), photo())
        b = photo()
        b["smoothed"] = 2.9
        r = gc.combine(photo(), b)
        self.assertEqual(r["grade"], good["grade"])                          # it never changes the grade by itself
        self.assertLessEqual(r["range"][0], good["range"][0] - 1)
        self.assertGreaterEqual(r["range"][1], min(10, good["range"][1] + 1)) if good["range"][1] < 10 else None
        self.assertEqual(r["confidence"], "low")
        self.assertTrue(any("over-sharpened or grainy" in a for a in r["asks"]))

    def test_an_ordinary_pair_is_unchanged(self):
        r = gc.combine(photo(), photo())
        self.assertFalse(any("over-sharpened" in a for a in r["asks"]))

    def test_a_front_with_no_flat_area_is_not_called_hidden_when_the_back_was_softened(self):
        f = photo()
        f["surface"] = {"share": None, "area": 0, "spots": [], "hidden": 1.0, "noflat": True}
        b = photo()
        plain = gc.combine(f, b)
        b2 = dict(photo(), smoothed=2.9)
        soft = gc.combine(f, b2)
        self.assertIn("front", plain["subscores"]["surface"]["hidden"])        # as sent: exactly as before
        self.assertNotIn("front", soft["subscores"]["surface"]["hidden"])

    def test_a_softened_back_is_always_low_confidence_even_when_the_surface_reads_clean(self):
        for edge, corner in ((0.0, 0.0), (0.5, 0.8)):
            r = gc.combine(photo(edge=edge, corner=corner), dict(photo(edge=edge, corner=corner), smoothed=2.9))
            self.assertEqual(r["confidence"], "low")

    def test_corners_and_edges_far_under_a_clean_surface_on_a_softened_back_blame_the_sharpening(self):
        b = dict(photo(edge=0.5, corner=0.8, surface=0.0), smoothed=2.9)
        plain = gc.combine(photo(edge=0.5, corner=0.8), photo(edge=0.5, corner=0.8))
        r = gc.combine(photo(edge=0.5, corner=0.8), b)
        self.assertEqual(r["grade"], plain["grade"])                                   # the grade is not raised
        self.assertTrue(any("can be the sharpening itself" in a for a in r["asks"]))
        self.assertFalse(any("can be the sharpening itself" in a for a in plain["asks"]))

    def test_no_sharpening_text_when_corners_and_edges_agree_with_the_surface(self):
        r = gc.combine(photo(), dict(photo(), smoothed=2.9))
        self.assertFalse(any("can be the sharpening itself" in a for a in r["asks"]))


class CarriedOnPhotoTest(unittest.TestCase):
    """A blurry / small / glare-hit photo the person chose to carry on with is measured but never trusted like a good one."""

    def soft(self, code="blurry"):
        p = photo()
        p["soft"] = [{"code": code, "text": "x"}]
        return p

    def test_the_grade_is_held_and_the_range_is_wider_and_it_says_so(self):
        good = gc.combine(photo(), photo())
        soft = gc.combine(self.soft(), photo())
        self.assertLessEqual(soft["grade"], gc.SOFT_CAP)
        self.assertLessEqual(soft["range"][0], good["range"][0] - 1)
        self.assertEqual(soft["confidence"], "low")
        self.assertTrue(any("carry on with the front photo" in a and "blurry" in a for a in soft["asks"]))

    def test_each_soft_reason_has_its_own_words(self):
        for code, word in (("too_small", "small in the picture"), ("glare", "bright spot")):
            self.assertTrue(any(word in a for a in gc.combine(photo(), self.soft(code))["asks"]), code)

    def test_a_good_photo_pair_is_unchanged(self):
        r = gc.combine(photo(), photo())
        self.assertFalse(any("carry on" in a for a in r["asks"]))

    def test_it_never_raises_the_grade(self):
        worn = photo(corner=0.4, edge=0.3)
        worn_soft = dict(worn, soft=[{"code": "blurry", "text": "x"}])
        self.assertLessEqual(gc.combine(worn_soft, photo())["grade"], gc.combine(worn, photo())["grade"])


class SurveyTest(unittest.TestCase):
    """feature/scratch-question: the person's own look at scratches and dents can only lower the surface score."""
    RANK = {"low": 0, "medium": 1, "high": 2}

    def test_skipping_gives_exactly_the_same_result(self):
        base = gc.combine(photo(), photo())
        for skipped in (None, {}, {"front": {}, "back": None}, {"front": {"scratches": None}}):
            r = gc.combine(photo(), photo(), skipped)
            self.assertEqual(r, base, skipped)
            self.assertNotIn("source", r["subscores"]["surface"])

    def test_every_answer_on_a_clean_card(self):
        base = gc.combine(photo(), photo())
        self.assertEqual(base["subscores"]["surface"]["score"], 10)
        want = {("scratches", "none"): 10, ("scratches", "light"): 8, ("scratches", "deep"): 5, ("dents", "none"): 10, ("dents", "light"): 7, ("dents", "deep"): 4,
                ("creases", "none"): 10, ("creases", "light"): 4, ("creases", "clear"): 3}
        for (kind, level), cap in want.items():
            for side in ("front", "back"):
                r = gc.combine(photo(), photo(), {side: {kind: level}})
                self.assertEqual(r["subscores"]["surface"]["score"], cap, (kind, level, side))
                self.assertLessEqual(r["grade"], base["grade"])

    def test_the_worst_answer_counts(self):
        r = gc.combine(photo(), photo(), {"front": {"scratches": "light"}, "back": {"dents": "deep", "scratches": "none"}})
        self.assertEqual(r["subscores"]["surface"]["score"], 4)

    def test_a_crease_the_person_sees_holds_the_whole_grade_and_range(self):
        for level, cap in (("light", 4), ("clear", 3)):
            for side in ("front", "back"):
                r = gc.combine(photo(), photo(), {side: {"creases": level}})
                self.assertLessEqual(r["grade"], cap, (level, side))
                self.assertLessEqual(r["range"][1], cap)
                self.assertLessEqual(r["range"][0], r["grade"])
                self.assertIsNone(r["crease"])
                self.assertTrue(any("holds the whole grade" in a for a in r["asks"]))
        self.assertEqual(gc.combine(photo(), photo(), {"front": {"creases": "none"}}), gc.combine(photo(), photo(), {"front": {"creases": "none"}}))
        base = gc.combine(photo(), photo())
        none = gc.combine(photo(), photo(), {"front": {"creases": "none"}})
        self.assertEqual((none["grade"], none["range"]), (base["grade"], base["range"]))

    def test_a_dent_is_not_a_crease(self):
        r = gc.combine(photo(), photo(), {"back": {"dents": "deep"}})
        self.assertGreater(r["grade"], 4)                 # a deep dent lowers the surface, it does not hold the whole grade like a crease does

    def test_none_never_raises_a_worn_or_hidden_surface(self):
        worn = photo(surface=0.01)
        base = gc.combine(photo(), worn)
        r = gc.combine(photo(), worn, {"front": {"scratches": "none", "dents": "none"}, "back": {"scratches": "none", "dents": "none"}})
        self.assertEqual(r["subscores"]["surface"]["score"], base["subscores"]["surface"]["score"])
        self.assertEqual(r["grade"], base["grade"])
        self.assertTrue(any("does not change the score" in a for a in r["asks"]))

    def test_the_result_says_which_part_came_from_the_photos_and_which_from_the_person(self):
        r = gc.combine(photo(), photo(), {"back": {"scratches": "deep"}})
        src = r["subscores"]["surface"]["source"]
        self.assertEqual((src["photos"], src["you"]), (10, 5))
        self.assertIn("comes from the photos", r["subscores"]["surface"]["text"])
        self.assertIn("answers you gave lowered it to 5", r["subscores"]["surface"]["text"])
        self.assertTrue(any("You said deep scratches on the back" in a for a in r["asks"]))
        worse = photo(surface=0.02)
        worse["surface"]["spots"] = [{"x": 10, "y": 10, "r": 5}]
        same = gc.combine(photo(), worse, {"back": {"scratches": "light"}})              # the photos are already worse than the answer
        self.assertIsNone(same["subscores"]["surface"]["source"]["you"])

    def test_an_unread_surface_is_not_filled_in_by_a_gentle_answer(self):
        f, b = photo(), photo()
        for ph in (f, b):
            ph["surface"] = {"share": None, "area": 0, "spots": [], "hidden": 0.0}
        base = gc.combine(f, b)
        self.assertIsNone(base["subscores"]["surface"]["score"])
        r = gc.combine(f, b, {"front": {"scratches": "none"}})               # "none" fills nothing in
        self.assertEqual(r["grade"], base["grade"])
        self.assertEqual(r["range"], base["range"])
        self.assertEqual(r["confidence"], base["confidence"])
        self.assertIsNone(r["subscores"]["surface"]["score"])
        r = gc.combine(f, b, {"front": {"scratches": "light"}})              # a worse answer than everything else may pull it down, never up
        self.assertLessEqual(r["grade"], base["grade"])
        self.assertLessEqual(r["range"][1], base["range"][1])

    def test_nonsense_answers_are_refused(self):
        for bad in ("x", {"side": {"scratches": "light"}}, {"front": {"scratches": "huge"}}, {"front": {"holes": "light"}}, {"front": "light"}, [1],
                    {"front": {"creases": "deep"}}, {"front": {"scratches": "clear"}}):
            with self.assertRaises(ValueError):
                gc.combine(photo(), photo(), bad)

    def test_never_better_over_many_made_up_cards(self):
        import random
        R = random.Random(11)
        raised = 0
        for _ in range(3000):
            f, b = photo(edge=R.choice([0.0, 0.05, 0.3]), corner=R.choice([0.0, 0.1, 0.5]), surface=R.choice([0.0, 0.002, 0.01, 0.03])), photo(surface=R.choice([0.0, 0.004, 0.02]))
            if R.random() < 0.2:
                b["surface"] = {"share": None, "area": 0, "spots": [], "hidden": R.choice([0.0, 0.9])}
            ans = {s: {k: R.choice(gc.LEVELS_OF[k]) for k in ("scratches", "dents", "creases") if R.random() < 0.7} for s in gc.SURVEY_SIDES if R.random() < 0.8}
            a, c = gc.combine(f, b), gc.combine(f, b, ans)
            if not a["ok"]:
                continue
            if c["grade"] > a["grade"] or c["range"][0] > a["range"][0] or c["range"][1] > a["range"][1] or self.RANK[c["confidence"]] > self.RANK[a["confidence"]]:
                raised += 1
        self.assertEqual(raised, 0)


class SoftenedBackWithScratchAnswerTest(unittest.TestCase):
    """The softened-back rule (fix/grade-sharpened-low) and the person's own answers (feature/scratch-question) together:
    a softened back stays low confidence with the wider range, an answer can only lower the grade, a crease holds the whole grade, nothing raises a grade."""
    ANSWERS = [{"back": {"scratches": "none"}}, {"back": {"scratches": "light"}}, {"back": {"scratches": "deep"}}, {"back": {"dents": "light"}}, {"back": {"dents": "deep"}},
               {"front": {"scratches": "deep"}, "back": {"dents": "deep"}}, {"back": {"creases": "light"}}, {"back": {"creases": "clear"}}, {"front": {"creases": "clear"}}]

    def soft(self):
        b = photo()
        b["smoothed"] = 2.9
        return b

    def test_a_softened_back_stays_low_confidence_with_every_answer(self):
        for ans in self.ANSWERS:
            r = gc.combine(photo(), self.soft(), ans)
            self.assertEqual(r["confidence"], "low", ans)
            self.assertTrue(any("over-sharpened or grainy" in a for a in r["asks"]), ans)

    def test_no_answer_raises_the_grade_or_the_range_of_a_softened_back(self):
        base = gc.combine(photo(), self.soft())
        for ans in self.ANSWERS:
            r = gc.combine(photo(), self.soft(), ans)
            self.assertLessEqual(r["grade"], base["grade"], ans)
            self.assertLessEqual(r["range"][0], base["range"][0], ans)
            self.assertLessEqual(r["range"][1], base["range"][1], ans)

    def test_a_crease_holds_the_whole_grade_and_range_even_when_the_back_is_softened(self):
        for level, cap in (("light", 4), ("clear", 3)):
            for side in ("front", "back"):
                r = gc.combine(photo(), self.soft(), {side: {"creases": level}})
                self.assertLessEqual(r["grade"], cap)
                self.assertLessEqual(r["range"][1], cap)
                self.assertEqual(r["confidence"], "low")
                self.assertIsNone(r["crease"])

    def test_a_softened_back_with_an_answer_is_never_better_than_a_plain_one_made_up_cards(self):
        import random
        R = random.Random(5)
        for _ in range(1500):
            f = photo(edge=R.choice([0.0, 0.05, 0.3]), corner=R.choice([0.0, 0.1, 0.5]), surface=R.choice([0.0, 0.01, 0.03]))
            b = photo(edge=R.choice([0.0, 0.05, 0.3]), corner=R.choice([0.0, 0.1, 0.5]), surface=R.choice([0.0, 0.01, 0.03]))
            s = dict(b, smoothed=R.choice([2.5, 2.9, 3.5]))
            ans = {x: {k: R.choice(gc.LEVELS_OF[k]) for k in ("scratches", "dents", "creases") if R.random() < 0.6} for x in gc.SURVEY_SIDES if R.random() < 0.8}
            plain, soft = gc.combine(f, b), gc.combine(f, s, ans)
            if not plain["ok"]:
                continue
            self.assertLessEqual(soft["grade"], plain["grade"])
            self.assertEqual(soft["confidence"], "low")
