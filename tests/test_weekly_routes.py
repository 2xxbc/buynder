"""weekly_routes.py: archive list, latest, one edition, missing and bad addresses, no editions yet."""
import json
import os
import sys
import tempfile
import unittest

from flask import Flask

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import weekly_routes as wr  # noqa: E402


class Limiter:
    def limit(self, rule):
        return lambda fn: fn


def edition(slug, n_gain=5, n_drop=5):
    return {"slug": slug, "week_end": slug, "title": f"Weekly price movers {slug}", "description": "d",
            "gainers": [{"id": f"g{i}"} for i in range(n_gain)], "drops": [{"id": f"d{i}"} for i in range(n_drop)]}


class RoutesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["WEEKLY_DIR"] = self.tmp.name
        app = Flask(__name__)
        wr.init_app(app, limiter=Limiter())
        self.c = app.test_client()

    def tearDown(self):
        os.environ.pop("WEEKLY_DIR", None)
        self.tmp.cleanup()

    def put(self, slug, ed=None, raw=None):
        os.makedirs(os.path.join(self.tmp.name, "editions"), exist_ok=True)
        with open(os.path.join(self.tmp.name, "editions", slug + ".json"), "w") as f:
            f.write(raw if raw is not None else json.dumps(ed or edition(slug)))

    def test_nothing_published_yet(self):
        self.assertEqual(self.c.get("/weekly/latest").get_json(), {"edition": None})
        self.assertEqual(self.c.get("/weekly/editions").get_json(), {"editions": []})
        self.assertEqual(self.c.get("/weekly/2026-12-26").status_code, 404)

    def test_archive_newest_first_and_latest(self):
        self.put("2026-12-12")
        self.put("2026-12-26", edition("2026-12-26", 3, 4))
        self.put("2026-12-19")
        d = self.c.get("/weekly/editions").get_json()["editions"]
        self.assertEqual([e["slug"] for e in d], ["2026-12-26", "2026-12-19", "2026-12-12"])
        self.assertEqual((d[0]["gainers"], d[0]["drops"]), (3, 4))
        self.assertEqual(self.c.get("/weekly/latest").get_json()["edition"]["slug"], "2026-12-26")

    def test_old_editions_stay_readable_at_their_own_address(self):
        self.put("2026-12-12")
        self.put("2026-12-26")
        self.assertEqual(self.c.get("/weekly/2026-12-12").get_json()["edition"]["title"], "Weekly price movers 2026-12-12")

    def test_bad_addresses_and_broken_files(self):
        for bad in ("..", "2026-12-1", "latest-x", "2026-12-26.json", "%2e%2e"):
            self.assertEqual(self.c.get(f"/weekly/{bad}").status_code, 404, bad)
        self.put("2026-12-05", raw="{not json")
        self.assertEqual(self.c.get("/weekly/2026-12-05").status_code, 404)
        self.assertEqual(self.c.get("/weekly/editions").get_json(), {"editions": []})      # a broken file is skipped, not fatal
        self.assertEqual(self.c.get("/weekly/latest").get_json(), {"edition": None})


if __name__ == "__main__":
    unittest.main()
