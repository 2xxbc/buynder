"""/card-prices makes up to 6 PokeTrace calls in a row. One time limit for the whole card (PRICE_TIME_LIMIT); what did not load is marked
"loaded: false" (never "no sales", never a guessed price) and is kept only briefly.  Uses a fake slow PokeTrace; no network, no database."""
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402

TODAY = datetime.now(timezone.utc).date().isoformat()
ID = "abcdef12-3456-7890-abcd-ef1234567890"
CONDS = ["NEAR_MINT", "LIGHTLY_PLAYED", "MODERATELY_PLAYED", "HEAVILY_PLAYED", "DAMAGED"]
DETAIL = {"data": {"prices": {"tcgplayer": {c: {"avg": 10 + i, "lastUpdated": TODAY} for i, c in enumerate(CONDS)}}}}
HIST = {"data": [{"date": TODAY, "source": "tcgplayer", "saleCount": 12, "avg": 10, "low": 9, "high": 11}]}


class Fake:
    """poketrace_get stand-in: the card detail answers at once; each history call takes `delay` seconds or fails."""
    def __init__(self, delay=0.0, fail=(), raise_on=()):
        self.delay, self.fail, self.raise_on, self.calls = delay, set(fail), set(raise_on), []

    def __call__(self, path, params=None, timeout=15):
        self.calls.append((path, timeout))
        if path.endswith(ID):
            return 200, DETAIL
        cond = path.split("/prices/")[1].split("/")[0]
        time.sleep(self.delay)
        if cond in self.raise_on:
            import requests
            raise requests.exceptions.ReadTimeout("slow")
        if cond in self.fail:
            return 503, None
        return 200, HIST


class CardPricesLimit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.object(self.app, "PRICE_CACHE_DIR", self.tmp.name), mock.patch.dict(self.app.PT_REMAINING, {"value": None})):
            p.start()
            self.addCleanup(p.stop)

    def get(self, fake, limit=20):
        with mock.patch.object(self.app, "poketrace_get", fake), mock.patch.object(self.app, "PRICE_TIME_LIMIT", limit):
            t = time.monotonic()
            r = self.app.app.test_client().get(f"/card-prices/{ID}")
            return r, time.monotonic() - t

    def test_fast_card_is_unchanged(self):
        r, _ = self.get(Fake())
        j = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertTrue(j["counts_available"])
        self.assertTrue(all(e["status"] == "ok" and "loaded" not in e for e in j["conditions"].values()), j["conditions"])
        self.assertGreater(self.app.read_price_cache(ID)["expires"], time.time() + 5 * 3600)       # kept for 6 hours

    def test_slow_poketrace_stops_at_the_limit_and_marks_the_rest_not_loaded(self):
        r, took = self.get(Fake(delay=0.7), limit=2)
        j = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertLess(took, 2 + 1.5, took)                         # (6 calls x 0.7 s would be 3.5 s; with a 15 s call each it would be 75 s)
        loaded = [c for c in CONDS if j["conditions"][c].get("loaded") is not False]
        missing = [c for c in CONDS if j["conditions"][c].get("loaded") is False]
        self.assertTrue(loaded and missing, (loaded, missing))
        self.assertEqual(loaded, CONDS[:len(loaded)])               # in order: the first ones made it
        for c in missing:
            e = j["conditions"][c]
            self.assertIsNone(e["price"])
            self.assertIsNone(e["status"], "not loaded must never read as 'none' (no recent sales)")
            self.assertIsNone(j["prices"][c])
        for c in loaded:
            self.assertEqual(j["conditions"][c]["status"], "ok")
        self.assertTrue(j["counts_available"])
        self.assertLess(self.app.read_price_cache(ID)["expires"], time.time() + 3600)               # kept for 30 minutes only

    def test_each_call_gets_only_the_time_that_is_left(self):
        fake = Fake(delay=0.6)
        self.get(fake, limit=2)
        history_timeouts = [t for p, t in fake.calls if "/history" in p]
        self.assertTrue(all(t <= 2 for t in history_timeouts), history_timeouts)
        self.assertEqual(history_timeouts, sorted(history_timeouts, reverse=True))      # shrinking

    def test_a_failed_call_is_not_loaded_not_no_sales(self):
        r, _ = self.get(Fake(fail={"LIGHTLY_PLAYED"}, raise_on={"HEAVILY_PLAYED"}))
        j = r.get_json()
        self.assertEqual(r.status_code, 200)
        for c in ("LIGHTLY_PLAYED", "HEAVILY_PLAYED"):
            self.assertIs(j["conditions"][c]["loaded"], False, c)
            self.assertIsNone(j["conditions"][c]["status"])
        for c in ("NEAR_MINT", "MODERATELY_PLAYED", "DAMAGED"):
            self.assertEqual(j["conditions"][c]["status"], "ok")
        self.assertLess(self.app.read_price_cache(ID)["expires"], time.time() + 3600)

    def test_nothing_loaded_is_the_old_no_counts_answer(self):
        r, _ = self.get(Fake(fail=set(CONDS)))
        j = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertFalse(j["counts_available"])
        self.assertTrue(all("loaded" not in e for e in j["conditions"].values()))
        self.assertLess(self.app.read_price_cache(ID)["expires"], time.time() + 3600)


if __name__ == "__main__":
    unittest.main()
