"""agents/weekly_edition.py + weekly_text.py: the picking rules, no duplicates, old data, fewer than 10 cards, the words."""
import gzip
import json
import os
import re
import sys
import tempfile
import types
import unittest
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "agents"))
import weekly_edition as we  # noqa: E402
import weekly_text as wt  # noqa: E402

NOW = datetime(2026, 12, 26, 5, 0, 0)
SAT = date(2026, 12, 26)


def card(i, price=20.0, sales=100, set_slug="set-a", name=None, number=None, variant="Normal", avg7d=None, avg30d=None, tcg=None, synced=None):
    return {"poketrace_id": f"id-{i}", "name": name or f"Card {i}", "set_slug": set_slug, "set_name": set_slug.upper(), "card_number": number or f"{i:03d}/200",
            "rarity": "Rare", "image_url": "u", "avg": price, "avg7d": avg7d if avg7d is not None else price, "avg30d": avg30d or price,
            "sale_count": sales, "last_synced": synced or NOW - timedelta(hours=2), "tcgplayer_id": (1000 + i) if tcg is not None else None, "variant": variant}


def world(*specs):
    """specs: (card, price_before, sales_before). Returns rows, tcg, snapshot."""
    rows, snap, tcg = {}, {}, {}
    for c, before, sales0 in specs:
        rows[c["poketrace_id"]] = c
        snap[c["poketrace_id"]] = [before, sales0]
    return rows, tcg, snap


def up(i, pct, **kw):
    """A card whose price rose pct% on 20 sales this week."""
    before = 20.0
    return card(i, price=round(before * (1 + pct / 100), 2), sales=120, **kw), before, 100


class PickTest(unittest.TestCase):
    def pick(self, *specs, tcg=None, prev=(), prev_keys=()):
        rows, t, snap = world(*specs)
        g, d, stats = we.pick(rows, tcg or t, snap, set(prev), set(prev_keys))
        return [c["id"] for c in g], [c["id"] for c in d], stats

    def test_five_and_five_ordered_by_size_of_move(self):
        specs = []
        for i in range(1, 8):                                                   # seven risers, +11% .. +17%... each in its own set
            specs.append((card(i, price=round(20 * (1 + (10 + i) / 100), 2), sales=120, set_slug=f"up{i}"), 20.0, 100))
        for i in range(1, 8):                                                   # seven fallers
            specs.append((card(10 + i, price=round(20 * (1 - (10 + i) / 100), 2), sales=120, set_slug=f"dn{i}"), 20.0, 100))
        g, d, _ = self.pick(*specs)
        self.assertEqual(g, ["id-7", "id-6", "id-5", "id-4", "id-3"])          # biggest rise first, only five
        self.assertEqual(d, ["id-17", "id-16", "id-15", "id-14", "id-13"])     # biggest fall first, only five

    def test_minimum_price(self):
        c = card(1, price=4.0, sales=200)
        g, d, st = self.pick((c, 2.0, 100))                                     # +100% but under $5
        self.assertEqual((g, d), ([], []))
        self.assertIn("price under the minimum", st["rejected"])
        c = card(2, price=8.0, sales=200)
        self.assertEqual(self.pick((c, 4.0, 100))[0], [])                       # was under $5 a week ago

    def test_minimum_sales_this_week_and_ever(self):
        self.assertEqual(self.pick((card(1, price=30, sales=105), 20.0, 100))[0], [])        # 5 sales this week
        self.assertEqual(self.pick((card(1, price=30, sales=106), 20.0, 100))[0], ["id-1"])  # 6 is enough
        self.assertEqual(self.pick((card(1, price=30, sales=29), 20.0, 10))[0], [])          # 29 ever
        self.assertEqual(self.pick((card(1, price=30, sales=100), 20.0, 120))[0], [])        # counter went down: not trusted

    def test_move_too_small(self):
        g, d, st = self.pick((card(1, price=21.0, sales=120), 20.0, 100))       # +5%
        self.assertEqual((g, d), ([], []))
        self.assertIn("move too small", st["rejected"])

    def test_one_day_spike_is_skipped(self):
        c = card(1, price=40.0, sales=120, avg7d=20.0)                          # today double its 7-day average
        self.assertEqual(self.pick((c, 20.0, 100))[0], [])

    def test_disagreement_with_tcgplayer_is_skipped(self):
        c = card(1, price=30.0, sales=120, tcg=1)
        self.assertEqual(self.pick((c, 20.0, 100), tcg={(1001, "Normal"): 15.0})[0], [])     # we say 30, TCGplayer says 15
        self.assertEqual(self.pick((c, 20.0, 100), tcg={(1001, "Normal"): 28.0})[0], ["id-1"])

    def test_huge_move_needs_tcgplayer_to_confirm(self):
        c = card(1, price=60.0, sales=120)                                     # +200%, no TCGplayer price
        self.assertEqual(self.pick((c, 20.0, 100))[0], [])
        c = card(1, price=60.0, sales=120, tcg=1)
        self.assertEqual(self.pick((c, 20.0, 100), tcg={(1001, "Normal"): 58.0})[0], ["id-1"])

    def test_one_printing_per_card(self):
        a = card(1, price=30.0, sales=300, name="Gengar", number="050/088", variant="Normal")
        b = card(2, price=36.0, sales=140, name="Gengar", number="050/088", variant="Reverse_Holofoil")
        g, _, st = self.pick((a, 20.0, 100), (b, 20.0, 100))
        self.assertEqual(g, ["id-1"])                                           # the printing with more sales this week (200 vs 40)
        self.assertEqual(st["after_one_printing"], 1)

    def test_at_most_two_per_set(self):
        specs = [(card(i, price=30 + i, sales=120, set_slug="same"), 20.0, 100) for i in range(1, 6)]
        self.assertEqual(len(self.pick(*specs)[0]), 2)

    def test_repeat_from_last_week_only_with_a_big_new_move(self):
        small = up(1, 15)
        big = up(2, 30)
        g, _, st = self.pick(small, big, prev=["id-1", "id-2"])
        self.assertEqual(g, ["id-2"])                                          # +15% repeat dropped, +30% allowed back
        self.assertEqual(st["skipped_repeats"], 1)
        # same card under another printing id is also a repeat (matched by card, not id)
        key = we.card_key(small[0])
        self.assertEqual(self.pick(small, prev_keys=[key])[0], [])

    def test_fewer_than_five_is_fine(self):
        g, d, _ = self.pick(up(1, 25), (card(2, price=14.0, sales=120, set_slug="b"), 20.0, 100))
        self.assertEqual((g, d), (["id-1"], ["id-2"]))

    def test_a_card_with_no_price_a_week_ago_is_ignored(self):
        rows = {"id-1": card(1, price=30, sales=200)}
        g, d, st = we.pick(rows, {}, {})
        self.assertEqual((g, d), ([], []))
        self.assertIn("no price a week ago", st["rejected"])


class DumpTest(unittest.TestCase):
    def test_parse_values_handles_quotes_nulls_numbers(self):
        rows = we.parse_values("('a-1','O\\'Neil''s card','x, (y)',12.50,NULL,7,-3),('b-2','','\\\\',0.1,NULL,0,1);")
        self.assertEqual(rows[0], ["a-1", "O'Neil's card", "x, (y)", 12.5, None, 7, -3])
        self.assertEqual(rows[1], ["b-2", "", "\\", 0.1, None, 0, 1])

    def test_from_dump_reads_cards_and_tcg_prices(self):
        line = ("INSERT INTO `market_cards` VALUES ('id-1','Alakazam','base-set','Base Set','001/102','Holo Rare','http://x/y.webp',72.47,72.47,74.02,75.24,NULL,392,NULL,"
                "'2026-12-19 03:00:44',1,'2026-12-13 03:49:28',42346,'poketrace','Holofoil');\n"
                "INSERT INTO `tcgplayer_prices` VALUES (42346,'Holofoil',23,1.0,2.0,3.0,70.5,NULL,'2026-12-19','2026-12-19 20:50:00');\n")
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "dump.sql.gz")
            with gzip.open(path, "wt") as fh:
                fh.write("-- header\n" + line)
            cards, tcg = we.from_dump(path)
        self.assertEqual(cards["id-1"]["avg"], 72.47)
        self.assertEqual(cards["id-1"]["sale_count"], 392)
        self.assertEqual(cards["id-1"]["variant"], "Holofoil")
        self.assertEqual(cards["id-1"]["last_synced"], datetime(2026, 12, 19, 3, 0, 44))
        self.assertEqual(tcg[(42346, "Holofoil")], 70.5)


class FreshnessTest(unittest.TestCase):
    def test_fresh_data_passes(self):
        rows = {f"id-{i}": card(i) for i in range(10)}
        self.assertIsNone(we.freshness_problem(rows, NOW))

    def test_old_data_is_refused(self):
        rows = {f"id-{i}": card(i, synced=NOW - timedelta(hours=50)) for i in range(10)}
        self.assertIn("hours old", we.freshness_problem(rows, NOW))

    def test_a_half_finished_sweep_is_refused(self):
        rows = {f"id-{i}": card(i, synced=NOW - timedelta(hours=1 if i < 5 else 100)) for i in range(10)}
        self.assertIn("5", we.freshness_problem(rows, NOW).replace("50%", "5"))

    def test_empty_table(self):
        self.assertIn("empty", we.freshness_problem({}, NOW))


class PublishTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        we.WEEKLY_DIR = self.tmp.name
        self.sent = []
        self.args = types.SimpleNamespace(dry_run=False, force=False, baseline_dump=None)

    def tearDown(self):
        self.tmp.cleanup()

    def run_it(self, rows, base=True, args=None):
        if base:
            we.save_snapshot((SAT - timedelta(days=7)).isoformat(), {k: dict(v, avg=20.0, sale_count=100) for k, v in rows.items()})
        return we.publish(rows, {}, NOW, SAT, SAT, args or self.args, notify_fn=lambda text, dry: self.sent.append((text, dry)))

    def rows(self, n_up=3, n_down=3):
        rows = {}
        for i in range(n_up):
            rows[f"id-{i}"] = card(i, price=30 + i, sales=130, set_slug=f"u{i}")
        for i in range(n_down):
            rows[f"id-{100 + i}"] = card(100 + i, price=12 - i, sales=130, set_slug=f"d{i}")
        return rows

    def test_publishes_and_tells_the_owner(self):
        self.assertEqual(self.run_it(self.rows()), 0)
        path = os.path.join(self.tmp.name, "editions", "2026-12-26.json")
        ed = json.load(open(path))
        self.assertEqual((len(ed["gainers"]), len(ed["drops"])), (3, 3))
        self.assertIn("Fewer than the usual five", " ".join(ed["intro"]))        # says so when fewer than 10
        self.assertEqual(len(self.sent), 1)
        self.assertIn("/weekly/2026-12-26", self.sent[0][0])

    def test_a_second_run_for_the_same_week_makes_no_duplicate(self):
        self.run_it(self.rows())
        path = os.path.join(self.tmp.name, "editions", "2026-12-26.json")
        first = open(path).read()
        again = we.publish(self.rows(1, 1), {}, NOW, SAT, SAT, self.args, notify_fn=lambda *a: self.sent.append(a))
        self.assertEqual(again, 0)
        self.assertEqual(open(path).read(), first)
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "editions")), ["2026-12-26.json"])
        self.assertEqual(len(self.sent), 1)                                       # no second DM

    def test_old_data_publishes_nothing_and_tells_the_owner(self):
        rows = {k: dict(v, last_synced=NOW - timedelta(hours=60)) for k, v in self.rows().items()}
        self.assertEqual(self.run_it(rows), 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "editions")))
        self.assertIn("NOT published", self.sent[0][0])

    def test_no_baseline_saves_today_and_tells_the_owner(self):
        self.assertEqual(self.run_it(self.rows(), base=False), 1)
        self.assertTrue(os.path.exists(os.path.join(self.tmp.name, "snapshots", "2026-12-26.json.gz")))
        self.assertIn("no saved price list", self.sent[0][0])

    def test_too_few_cards_publishes_nothing(self):
        self.assertEqual(self.run_it(self.rows(1, 1)), 1)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "editions")))
        self.assertIn("only 2 cards", self.sent[0][0])

    def test_dry_run_saves_and_sends_nothing(self):
        self.args.dry_run = True
        self.assertEqual(self.run_it(self.rows()), 0)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "editions")))
        self.assertEqual(self.sent, [])

    def test_last_weeks_cards_are_not_repeated_next_week(self):
        self.run_it(self.rows())
        next_sat = SAT + timedelta(days=7)
        # same cards, +10% more: a repeat with a small new move
        rows2 = {k: dict(v, avg=round(v["avg"] * 1.1, 2), sale_count=v["sale_count"] + 60) for k, v in self.rows().items()}
        we.save_snapshot((next_sat - timedelta(days=7)).isoformat(), self.rows())
        out = we.publish(rows2, {}, NOW + timedelta(days=7), next_sat, next_sat, self.args, notify_fn=lambda t, d: self.sent.append((t, d)))
        self.assertEqual(out, 1)                                                  # nothing new enough: no edition rather than a repeat
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "editions", next_sat.isoformat() + ".json")))


class WordsTest(unittest.TestCase):
    ITEM = {"id": "x1", "name": "Gengar", "price_now": 9.65, "price_before": 6.89, "change_pct": 40.1, "sales_week": 170, "avg30d": 7.33}

    def texts(self, kind, n=60, **over):
        out = []
        for i in range(n):
            item = dict(self.ITEM, id=f"c{i}", **over)
            if kind == "drop":
                item.update(price_now=6.89, price_before=9.65, change_pct=-28.6)
            out.append(wt.card_text(item, kind, f"2026-12-{i}"))
        return out

    def test_states_the_numbers(self):
        t = wt.card_text(dict(self.ITEM), "gain", "2026-12-26")
        for needle in ("$6.89", "$9.65", "40.1%", "170 sales", "$7.33"):
            self.assertIn(needle, t)

    def test_collector_lines(self):
        self.assertTrue(all(re.search(r"own|collection|Owners", t) for t in self.texts("gain")))
        self.assertTrue(all(re.search(r"wanted|wish list|waiting|look", t) for t in self.texts("drop")))

    def test_never_gives_a_reason_or_advice(self):
        banned = re.compile(r"\b(buy|buying|invest|investment|sell now|should sell|guarantee|will rise|will fall|going to|because|due to|thanks to|"
                            r"hype|tournament|news|rumou?r|meta|streamer|youtube|set to|bound to)\b", re.I)
        for kind in ("gain", "drop"):
            for t in self.texts(kind):
                self.assertIsNone(banned.search(t), t)

    def test_says_we_do_not_know_why(self):
        self.assertTrue(all(re.search(r"not why|can't tell|isn't something our data|reason", t) for t in self.texts("gain")))

    def test_varied_but_repeatable(self):
        ts = self.texts("gain")
        self.assertGreater(len(set(ts)), 20)
        self.assertEqual(ts, self.texts("gain"))

    def test_thin_market_is_flagged_only_when_thin(self):
        thin = " ".join(self.texts("gain", sales_week=4))
        self.assertRegex(thin, r"not many sales|few sales|thin market")
        self.assertNotRegex(" ".join(self.texts("gain", sales_week=80)), r"not many sales|few sales|thin market")

    def test_disclaimer(self):
        self.assertIn("not financial advice", wt.DISCLAIMER)
        self.assertIn("up or down", wt.DISCLAIMER)


if __name__ == "__main__":
    unittest.main()
