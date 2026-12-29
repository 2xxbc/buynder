"""sync_market.py with a fake database and a fake PokeTrace (no network, no MySQL).
Run:  venv/bin/python -m unittest tests.test_sync_market -v"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sync_market  # noqa: E402


class FakeCursor:
    def __init__(self, db):
        self.db, self.result = db, []

    def execute(self, sql, args=()):
        if "information_schema" in sql:
            self.result = [{"n": 1 if ("tcgplayer_id" in sql and self.db.tcg) else 0}]
        elif sql.lstrip().startswith("SELECT slug"):
            self.result = [{"slug": s, "name": s} for s in self.db.sets]
        elif "INSERT INTO market_cards" in sql:
            self.db.saved.append(args[0])
            self.db.sql.append((sql, args))
        elif sql.lstrip().startswith("UPDATE tracked_sets"):
            self.db.stamped.append(args[0])

    def fetchone(self):
        return self.result[0]

    def fetchall(self):
        return self.result

    def close(self):
        pass


class FakeDB:
    def __init__(self, sets):
        self.sets, self.saved, self.stamped, self.tcg, self.sql = sets, [], [], False, []

    def cursor(self, dictionary=False):
        return FakeCursor(self)

    def commit(self):
        pass

    def close(self):
        pass


def card(cid):
    return {"id": cid, "name": cid, "refs": {"tcgplayerId": "4242", "cardmarketId": None}, "variant": "Reverse_Holofoil", "prices": {"tcgplayer": {"NEAR_MINT": {"avg": 1.0, "saleCount": 3}}}}


class FakePokeTrace:
    """Each set has 3 pages (cursor None -> 'p2' -> 'p3'). `down` = set of (slug, cursor) that fail;
    `heal_after_pause` makes them work once the retry pause has passed."""
    def __init__(self, down=(), heal_after_pause=True):
        self.down, self.heal, self.healed, self.calls = set(down), heal_after_pause, False, []

    def get(self, url, headers=None, params=None, timeout=None):
        slug, cur = params["set"], params.get("cursor")
        self.calls.append((slug, cur))
        resp = mock.Mock()
        if (slug, cur) in self.down and not self.healed:
            resp.status_code, resp.text = 525, "cloudflare"
            return resp
        nxt = {None: "p2", "p2": "p3", "p3": None}[cur]
        resp.status_code = 200
        resp.json.return_value = {"data": [card(f"{slug}-{cur or 'p1'}-{i}") for i in range(2)],
                                  "pagination": {"hasMore": nxt is not None, "nextCursor": nxt}}
        return resp

    def sleep(self, seconds):
        if seconds == sync_market.RETRY_PAUSE and self.heal:
            self.healed = True


class SweepTest(unittest.TestCase):
    def run_sweep(self, sets, api):
        db = FakeDB(sets)
        with mock.patch.object(sync_market.mysql.connector, "connect", return_value=db), \
             mock.patch.object(sync_market.requests, "get", side_effect=api.get), \
             mock.patch.object(sync_market.time, "sleep", side_effect=api.sleep), \
             mock.patch("builtins.print") as out:
            sync_market.sweep()
        lines = [" ".join(str(a) for a in c.args) for c in out.call_args_list]
        return db, lines

    def test_all_good(self):
        db, lines = self.run_sweep(["a", "b"], FakePokeTrace())
        self.assertEqual(len(db.saved), 12)
        self.assertEqual(db.stamped, ["a", "b"])
        self.assertIn("Done. 12 cards saved, 6 requests, 0 failed pages.", lines)

    def test_mid_set_failure_resumes_from_that_page(self):
        api = FakePokeTrace(down={("a", "p2")})
        db, lines = self.run_sweep(["a", "b"], api)
        self.assertEqual(len(db.saved), 12)                        # nothing lost: a's pages 2 and 3 came back
        self.assertEqual(db.stamped, ["b", "a"])                   # a stamped only after it really finished
        self.assertNotIn(("a", None), api.calls[api.calls.index(("b", "p3")) + 1:])   # resumed, not restarted
        self.assertIn("Recovered 1 set(s) on the second try.", lines)
        self.assertIn("Done. 12 cards saved, 7 requests, 0 failed pages.", lines)   # pages fetched: a1, a2 (failed), b1-3, a2, a3

    def test_first_page_failure_resumes_from_the_start(self):
        db, _ = self.run_sweep(["a"], FakePokeTrace(down={("a", None)}))
        self.assertEqual(len(db.saved), 6)
        self.assertEqual(db.stamped, ["a"])

    def test_still_down_is_not_stamped(self):
        db, lines = self.run_sweep(["a", "b"], FakePokeTrace(down={("a", "p3")}, heal_after_pause=False))
        self.assertEqual(db.stamped, ["b"])                        # a is NOT marked swept, so a re-run retries it
        self.assertEqual(len(db.saved), 10)                        # a's pages 1-2 + all of b
        self.assertIn("Not finished (not stamped, a re-run picks them up): a", lines)
        self.assertTrue(lines[-1].endswith("1 failed pages."))

    def test_stores_tcgplayer_id_and_variant_once_migration_007_ran(self):
        db = FakeDB(["a"]); db.tcg = True
        with mock.patch.object(sync_market.mysql.connector, "connect", return_value=db), \
             mock.patch.object(sync_market.requests, "get", side_effect=FakePokeTrace().get), \
             mock.patch.object(sync_market.time, "sleep"), mock.patch("builtins.print"):
            sync_market.sweep()
        sql, args = db.sql[0]
        self.assertIn("tcgplayer_id", sql)
        self.assertEqual(args[-3:], (4242, "poketrace", "Reverse_Holofoil"))
        self.assertEqual(sql.count("%s"), len(args))

    def test_without_migration_007_the_insert_is_unchanged(self):
        db = FakeDB(["a"])
        with mock.patch.object(sync_market.mysql.connector, "connect", return_value=db), \
             mock.patch.object(sync_market.requests, "get", side_effect=FakePokeTrace().get), \
             mock.patch.object(sync_market.time, "sleep"), mock.patch("builtins.print"):
            sync_market.sweep()
        sql, args = db.sql[0]
        self.assertNotIn("tcgplayer_id", sql)
        self.assertEqual(len(args), 14)

    def test_ops_report_still_parses_the_summary(self):
        import re
        _, lines = self.run_sweep(["a"], FakePokeTrace())
        self.assertTrue(re.search(r"Done\. (\d+) cards saved, (\d+) requests, (\d+) failed pages", lines[-1]))


if __name__ == "__main__":
    unittest.main()
