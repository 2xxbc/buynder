"""LP+ / LP-: the one price rule (price_rules.lp_sign_price), with no database. python -m unittest tests.test_lp_sign_rule"""
import os
import sys
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import price_rules as pr  # noqa: E402

TODAY = date(2026, 12, 28)
NM, LP, MP = "NEAR_MINT", "LIGHTLY_PLAYED", "MODERATELY_PLAYED"


def day(ago, n, low, high, source="tcgplayer"):
    return {"date": (TODAY - timedelta(days=ago)).isoformat(), "sale_count": n, "low": low, "high": high, "source": source}


def entry(points, price=None, loaded=True, sales_30d=None):
    return {"price": price, "loaded": loaded, "sales": points, "sales_30d": sales_30d if sales_30d is not None else sum(p["sale_count"] for p in points)}


def conds(nm, lp, mp, lp_price=12.0):
    return {NM: entry(nm), LP: entry(lp, price=lp_price), MP: entry(mp)}


FIVE = lambda low, high, src="tcgplayer": [day(1, 5, low, high, src)]  # noqa: E731


class AverageOfTheLastFive(unittest.TestCase):
    def test_five_sales_on_one_day_are_valued_at_the_middle_of_low_and_high(self):
        avg, n, grouped = pr.last_sales_average([day(1, 5, 10, 20)], TODAY)
        self.assertEqual((avg, n, grouped), (15.0, 5, True))

    def test_more_than_five_on_the_last_day_use_only_five(self):
        avg, n, _ = pr.last_sales_average([day(1, 9, 10, 20), day(2, 4, 100, 100)], TODAY)
        self.assertEqual((avg, n), (15.0, 5))                       # the older day is not touched

    def test_the_day_split(self):
        # newest day 3 sales at 20, older day 4 sales at 10: 3 + only 2 of the older day = (60 + 20) / 5
        avg, n, _ = pr.last_sales_average([day(1, 3, 20, 20), day(3, 4, 10, 10)], TODAY)
        self.assertEqual((round(avg, 2), n), (16.0, 5))

    def test_single_sales_one_per_day(self):
        pts = [day(i, 1, p, p) for i, p in enumerate((10, 20, 30, 40, 50, 999), start=1)]
        avg, n, grouped = pr.last_sales_average(pts, TODAY)
        self.assertEqual((avg, n, grouped), (30.0, 5, False))        # the sixth sale is never used

    def test_fewer_than_five_uses_what_is_there(self):
        avg, n, _ = pr.last_sales_average([day(1, 2, 10, 10), day(5, 1, 40, 40)], TODAY)
        self.assertEqual((round(avg, 2), n), (20.0, 3))

    def test_sales_older_than_90_days_do_not_count(self):
        avg, n, _ = pr.last_sales_average([day(91, 5, 50, 50), day(90, 1, 10, 10)], TODAY)
        self.assertEqual((avg, n), (10.0, 1))                         # day 90 still counts, day 91 does not
        self.assertEqual(pr.last_sales_average([day(120, 5, 50, 50)], TODAY)[:2], (None, 0))

    def test_never_uses_the_smoothed_avg(self):
        p = day(1, 5, 10, 20)
        p["avg"] = 999
        self.assertEqual(pr.last_sales_average([p], TODAY)[0], 15.0)

    def test_one_site_only(self):
        pts = [day(1, 3, 100, 100, "ebay"), day(2, 5, 10, 10, "tcgplayer")]
        self.assertEqual(pr.last_sales_average(pts, TODAY, source="tcgplayer")[:2], (10.0, 5))
        self.assertEqual(pr.last_sales_average(pts, TODAY)[:2], (round((3 * 100 + 2 * 10) / 5, 10), 5))


class SignPrice(unittest.TestCase):
    def test_plus_is_halfway_between_near_mint_and_lightly_played(self):
        r = pr.lp_sign_price("+", conds(FIVE(40, 40), FIVE(20, 20), FIVE(8, 8)), TODAY)
        self.assertEqual((r["price"], r["status"], r["reason"]), (30.0, "ok", None))

    def test_minus_is_halfway_between_lightly_played_and_moderately_played(self):
        r = pr.lp_sign_price("-", conds(FIVE(40, 40), FIVE(20, 20), FIVE(8, 8), lp_price=20.0), TODAY)
        self.assertEqual((r["price"], r["status"]), (14.0, "ok"))

    def test_plain_lp_price_is_never_changed_by_this(self):
        c = conds(FIVE(40, 40), FIVE(20, 20), FIVE(8, 8), lp_price=12.0)
        pr.lp_sign_price("+", c, TODAY)
        self.assertEqual(c[LP]["price"], 12.0)

    def test_fewer_than_five_on_a_side_is_low_data_but_still_a_price(self):
        r = pr.lp_sign_price("+", conds(FIVE(40, 40), [day(1, 2, 20, 20)], FIVE(8, 8)), TODAY)
        self.assertEqual((r["price"], r["status"], r["lower"]["sales"]), (30.0, "low", 2))
        self.assertIn("Low data", pr.sign_note(r))

    def test_a_side_with_no_sale_falls_back_to_plain_lp_and_says_why(self):
        r = pr.lp_sign_price("-", conds(FIVE(40, 40), FIVE(20, 20), []), TODAY, )
        self.assertEqual((r["price"], r["status"], r["reason"]), (12.0, "fallback", "no_sales"))
        self.assertIn("plain Lightly played price", pr.sign_note(r))

    def test_only_old_sales_on_a_side_is_no_sale(self):
        r = pr.lp_sign_price("+", conds([day(100, 5, 40, 40)], FIVE(20, 20), FIVE(8, 8)), TODAY)
        self.assertEqual((r["status"], r["reason"]), ("fallback", "no_sales"))

    def test_history_not_loaded_falls_back_and_never_invents_a_number(self):
        c = conds(FIVE(40, 40), FIVE(20, 20), FIVE(8, 8))
        c[NM] = {"price": None, "loaded": False, "sales": [], "sales_30d": None}
        r = pr.lp_sign_price("+", c, TODAY)
        self.assertEqual((r["price"], r["status"], r["reason"]), (12.0, "fallback", "not_loaded"))
        c[NM] = {"price": None, "loaded": True, "sales": [], "sales_30d": None}      # the budget guard: counts were skipped
        self.assertEqual(pr.lp_sign_price("+", c, TODAY)["reason"], "not_loaded")

    def test_wrong_way_round_falls_back(self):
        for nm, lp in ((20, 20), (15, 20)):               # not above, and below
            r = pr.lp_sign_price("+", conds(FIVE(nm, nm), FIVE(lp, lp), FIVE(8, 8)), TODAY)
            self.assertEqual((r["status"], r["reason"], r["price"]), ("fallback", "wrong_order", 12.0))
        r = pr.lp_sign_price("-", conds(FIVE(40, 40), FIVE(8, 8), FIVE(9, 9)), TODAY)
        self.assertEqual((r["status"], r["reason"]), ("fallback", "wrong_order"))

    def test_no_plain_price_and_a_fallback_gives_no_price_at_all(self):
        r = pr.lp_sign_price("-", conds(FIVE(40, 40), FIVE(20, 20), [], lp_price=None), TODAY)
        self.assertEqual((r["price"], r["status"]), (None, "fallback"))

    def test_one_site_is_preferred_when_it_has_five_on_both_sides(self):
        nm = [day(1, 5, 40, 40, "tcgplayer"), day(1, 5, 90, 90, "ebay")]
        lp = [day(1, 5, 20, 20, "tcgplayer"), day(1, 5, 50, 50, "ebay")]
        r = pr.lp_sign_price("+", conds(nm, lp, FIVE(8, 8)), TODAY)
        self.assertEqual((r["price"], r["source"]), (30.0, "TCGplayer"))        # not the blend of both sites

    def test_sites_are_mixed_only_when_no_single_site_has_five_on_both_sides(self):
        nm = [day(1, 3, 40, 40, "tcgplayer"), day(2, 3, 60, 60, "ebay")]
        lp = [day(1, 5, 20, 20, "tcgplayer")]
        r = pr.lp_sign_price("+", conds(nm, lp, FIVE(8, 8)), TODAY)
        self.assertEqual(r["source"], "all sites")
        self.assertEqual(r["price"], round(((3 * 40 + 2 * 60) / 5 + 20) / 2, 2))
        self.assertTrue(r["grouped"])
        self.assertIn("About halfway", pr.sign_note(r))

    def test_note_in_plain_words(self):
        r = pr.lp_sign_price("+", conds([day(i, 1, 40, 40) for i in range(1, 6)], [day(i, 1, 20, 20) for i in range(1, 6)], FIVE(8, 8)), TODAY)
        self.assertEqual(pr.sign_note(r), "Halfway between the last 5 near mint and last 5 lightly played sales (TCGplayer, last 90 days).")

    def test_it_never_depends_on_what_the_grade_check_says(self):
        self.assertEqual(set(pr.SIGNS), {"+", "-"})                              # only Lightly played has signs, nothing else is defined
        self.assertEqual(set(pr.SIGN_PAIR), {"+", "-"})


def shown(nm=None, lp=None, mp=None):
    """The price each condition shows (None = no price shown)."""
    return {NM: nm, LP: lp, MP: mp}


def sales_conds(prices, nm=(40, 40), lp=(20, 20), mp=(8, 8)):
    """Five sales per condition (so the last-five rule has an answer) and these shown prices."""
    c = conds(FIVE(*nm), FIVE(*lp), FIVE(*mp), lp_price=prices[LP])
    c[NM]["price"], c[MP]["price"] = prices[NM], prices[MP]
    return c


class ShownNeighbours(unittest.TestCase):
    """Round 2: a plus/minus price lies BETWEEN the two prices shown next to it, else the middle of those two shown prices is used."""

    def test_inside_the_shown_prices_nothing_changes(self):
        r = pr.lp_sign_price("+", sales_conds(shown(nm=45, lp=15)), TODAY)       # last five say 30, which is between 15 and 45
        self.assertEqual((r["price"], r["status"], r["reason"]), (30.0, "ok", None))

    def test_above_the_near_mint_price_shown_uses_the_middle_of_the_shown_prices(self):
        r = pr.lp_sign_price("+", sales_conds(shown(nm=10, lp=7.19), nm=(20, 20), lp=(9, 9)), TODAY)      # last five say 14.50, but Near mint shows 10
        self.assertEqual((r["price"], r["status"], r["reason"]), (8.6, "between", "not_fit"))               # (10 + 7.19) / 2 = 8.595
        self.assertEqual(pr.sign_note(r), "Halfway between today's near mint and lightly played prices, because the last sales did not fit between them.")

    def test_below_the_lower_price_shown_too(self):
        r = pr.lp_sign_price("-", sales_conds(shown(lp=20, mp=15), lp=(20, 20), mp=(2, 2)), TODAY)        # last five say 11, but Moderately played shows 15
        self.assertEqual((r["price"], r["status"]), (17.5, "between"))

    def test_wrong_order_averages_but_both_shown_use_the_middle_of_the_shown_prices(self):
        r = pr.lp_sign_price("+", sales_conds(shown(nm=30, lp=20), nm=(10, 10), lp=(15, 15)), TODAY)      # averages 10 and 15: wrong way round
        self.assertEqual((r["price"], r["status"], r["reason"]), (25.0, "between", "wrong_order"))

    def test_wrong_order_averages_without_two_shown_prices_still_falls_back(self):
        r = pr.lp_sign_price("+", sales_conds(shown(lp=20), nm=(10, 10), lp=(15, 15)), TODAY)
        self.assertEqual((r["status"], r["reason"], r["price"]), ("fallback", "wrong_order", 20))

    def test_shown_prices_in_the_unusual_order_still_give_a_price_between_the_two(self):
        r = pr.lp_sign_price("+", sales_conds(shown(nm=7, lp=10)), TODAY)                                  # Near mint shows LESS than Lightly played today
        self.assertEqual((r["status"], r["price"]), ("between", 8.5))

    def test_only_one_neighbour_shown_never_goes_past_it(self):
        over = pr.lp_sign_price("+", sales_conds(shown(nm=25)), TODAY)                                    # 30 would be past the Near mint price 25
        self.assertEqual((over["status"], over["reason"]), ("fallback", "not_fit"))
        self.assertIn("wrong side of the near mint price shown", pr.sign_note(over, "plain"))
        under = pr.lp_sign_price("+", sales_conds(shown(lp=35)), TODAY)                                   # 30 would be under the Lightly played price 35
        self.assertEqual((under["status"], under["reason"]), ("fallback", "not_fit"))
        fine = pr.lp_sign_price("+", sales_conds(shown(nm=35)), TODAY)
        self.assertEqual((fine["status"], fine["price"]), ("ok", 30.0))
        minus_under = pr.lp_sign_price("-", sales_conds(shown(mp=20)), TODAY)                             # 14 would be under the Moderately played price 20
        self.assertEqual((minus_under["status"], minus_under["reason"]), ("fallback", "not_fit"))

    def test_no_shown_price_at_all_uses_the_last_five(self):
        r = pr.lp_sign_price("+", conds(FIVE(40, 40), FIVE(20, 20), FIVE(8, 8), lp_price=None), TODAY)
        self.assertEqual((r["price"], r["status"]), (30.0, "ok"))

    def test_tcgplayer_market_is_the_near_mint_price_shown_when_we_have_it(self):
        c = sales_conds(shown(nm=100, lp=15))                                                             # honest Near mint 100 would allow 30
        self.assertEqual(pr.lp_sign_price("+", c, TODAY)["status"], "ok")
        r = pr.lp_sign_price("+", c, TODAY, nm_market=25.0)                                              # but the page shows TCGplayer Market 25
        self.assertEqual((r["status"], r["price"]), ("between", 20.0))
        self.assertEqual(pr.shown_prices(c, 25.0)[NM], 25.0)

    def test_no_sales_and_not_loaded_still_fall_back_even_with_two_shown_prices(self):
        c = sales_conds(shown(nm=45, lp=15))
        c[MP]["sales"], c[LP]["sales"] = [], []
        self.assertEqual(pr.lp_sign_price("-", c, TODAY)["reason"], "no_sales")
        c = sales_conds(shown(nm=45, lp=15))
        c[NM].update(loaded=False, sales_30d=None, sales=[])
        self.assertEqual(pr.lp_sign_price("+", c, TODAY)["reason"], "not_loaded")

    def test_the_fallback_note_says_what_is_really_shown(self):
        r = pr.lp_sign_price("-", conds(FIVE(40, 40), FIVE(20, 20), [], lp_price=None), TODAY)           # no sale on a side AND no plain Lightly played price
        self.assertEqual(r["reason"], "no_sales")
        self.assertTrue(pr.sign_note(r).startswith("No price is shown, because"))
        self.assertIn("plain Lightly played has no recent sales either", pr.sign_note(r))
        self.assertTrue(pr.sign_note(r, "nm").startswith("Showing the Near mint price, because"))
        self.assertIn("and plain Lightly played has no recent sales", pr.sign_note(r, "nm"))
        self.assertTrue(pr.sign_note(r, "market").startswith("Showing the TCGplayer Market price (Near mint), because"))
        r2 = pr.lp_sign_price("-", conds(FIVE(40, 40), FIVE(20, 20), [], lp_price=12.0), TODAY)
        self.assertTrue(pr.sign_note(r2).startswith("Showing the plain Lightly played price, because"))

    def test_never_outside_the_shown_neighbours_over_many_varied_cards(self):
        import random
        R = random.Random(7)
        for _ in range(4000):
            def pts():
                return [day(R.choice((1, 3, 20, 80, 120)), R.choice((0, 1, 2, 5, 9)), lo, lo + R.choice((0, 2)), R.choice(("tcgplayer", "ebay"))) for lo in [R.choice((3, 8, 15, 30, 60))] for _ in range(R.choice((0, 1, 2, 4)))]
            c = {NM: entry(pts(), price=R.choice((None, 5.0, 12.0, 25.0, 70.0))), LP: entry(pts(), price=R.choice((None, 4.0, 10.0, 20.0, 50.0))),
                 MP: entry(pts(), price=R.choice((None, 3.0, 7.0, 14.0, 30.0)))}
            market = R.choice((None, None, 18.0, 90.0))
            sh = pr.shown_prices(c, market)
            for sign in "+-":
                r = pr.lp_sign_price(sign, c, TODAY, market)
                if r["status"] not in ("ok", "low", "between") or r["price"] is None:
                    continue
                up, lo = pr.SIGN_PAIR[sign]
                pu, pl = sh[up], sh[lo]
                if pu is not None and pl is not None:
                    self.assertTrue(min(pu, pl) - 1e-9 <= r["price"] <= max(pu, pl) + 1e-9, (sign, r["price"], pu, pl, r["status"]))
                elif pu is not None:
                    self.assertLessEqual(r["price"], pu + 1e-9)
                elif pl is not None:
                    self.assertGreaterEqual(r["price"], pl - 1e-9)


if __name__ == "__main__":
    unittest.main()
