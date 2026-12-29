"""Scan history: rows, owner-only photos, picks, 90-day cleanup, owner-only page. No network, MySQL or .env."""
import io
import json
import os
import tempfile
import time
import unittest
from unittest import mock

from PIL import Image

from appload import load_app
import scan_history as sh


class Cur:
    def __init__(self, db, dictionary=False):
        self.db, self.dictionary, self.lastrowid = db, dictionary, 41

    def execute(self, sql, args=()):
        self.db.sql.append((" ".join(sql.split()), args))
        if self.db.fail_insert and sql.lstrip().startswith("INSERT INTO scan_log"):
            raise RuntimeError("no such table: scan_log")
        if "FROM users WHERE" in sql:
            self.db.rows = [{"id": self.db.uid, "username": "tester", "email": "t@example.com"}]
        elif "MIN(id)" in sql:
            self.db.rows = [(self.db.first_user,)]
        elif "FROM scan_log s JOIN users" in sql:
            self.db.rows = self.db.scan_rows
        elif "SELECT id FROM scan_log" in sql:
            self.db.rows = [(i,) for i in self.db.old_ids]
        elif sql.startswith("SELECT id FROM products"):
            self.db.rows = [(5,)]
        elif "information_schema" in sql:
            self.db.rows = [{"IS_NULLABLE": "YES"}]
        elif "SELECT poketrace_id FROM products" in sql:
            self.db.rows = [("pt-1",)]
        elif "FROM market_cards" in sql:
            self.db.rows = [("pt-1", "Mew ex", "30th", "158")]
        else:
            self.db.rows = []

    def fetchone(self):
        return self.db.rows[0] if self.db.rows else None

    def fetchall(self):
        return list(self.db.rows)

    def close(self):
        pass


class DB:
    def __init__(self, uid=7, first_user=7, fail_insert=False):
        self.sql, self.rows, self.uid, self.first_user, self.fail_insert = [], [], uid, first_user, fail_insert
        self.scan_rows, self.old_ids, self.commits = [], [], 0

    def cursor(self, dictionary=False, buffered=False):
        return Cur(self, dictionary)

    def commit(self):
        self.commits += 1

    def close(self):
        pass


DATA = {"detected_name": "Mew", "matches": [{"poketrace_id": "pt-1", "match_score": 80}, {"poketrace_id": "pt-2", "match_score": 70}],
        "best_match": "pt-1", "how": "image", "unsure": False}


def png():
    b = io.BytesIO()
    Image.new("RGB", (40, 60), "red").save(b, "PNG")
    return b.getvalue()


class ModuleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        p = mock.patch.object(sh, "PHOTO_DIR", os.path.join(self.dir.name, "photos"))
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.dir.cleanup)
        e = mock.patch.dict(os.environ, {"SCAN_OWNER_IDS": ""})
        e.start()
        self.addCleanup(e.stop)

    def test_owner_default_is_the_first_account_and_env_overrides(self):
        self.assertEqual(sh.owner_ids(Cur(DB(first_user=3))), {3})
        with mock.patch.dict(os.environ, {"SCAN_OWNER_IDS": "4, 9"}):
            self.assertEqual(sh.owner_ids(Cur(DB(first_user=3))), {4, 9})

    def test_summary_columns(self):
        r = sh.summarize(dict(DATA, slab={"company": "PSA", "grade": "10", "cert": "164951311"}), 2750.4)
        self.assertEqual((r["how"], r["slab_company"], r["slab_grade"], r["best_match"], r["took_ms"]), ("slab", "PSA", "10", "pt-1", 2750))
        self.assertEqual(r["top_matches"], '[["pt-1", 80], ["pt-2", 70]]')
        self.assertEqual(sh.summarize({"matches": [], "how": "text", "confident": False}, 5)["confident"], 0)

    def test_owner_photo_saved_other_user_not(self):
        db = DB(first_user=7)
        sid = sh.log_scan(db, 7, DATA, 900, (png(), "png"))
        self.assertEqual(sid, 41)
        self.assertTrue(os.path.exists(os.path.join(sh.PHOTO_DIR, "41.png")))
        self.assertEqual(db.sql[-1][1][-1] if "has_photo" in db.sql[-1][0] else db.sql[1][1][-1], 1)
        other = DB(first_user=7)
        sh.log_scan(other, 8, DATA, 900, (png(), "png"))
        insert = [a for s, a in other.sql if s.startswith("INSERT INTO scan_log")][0]
        self.assertEqual(insert[-1], 0)                                       # has_photo = 0: results only
        self.assertEqual(sorted(os.listdir(sh.PHOTO_DIR)), ["41.png"])        # still only the owner's file

    def test_pick_is_scoped_to_the_users_own_scan_and_first_pick_wins(self):
        db = DB()
        sh.mark_picked(db, 7, 41, "pt-2", "collection")
        sql, args = db.sql[-1]
        self.assertIn("user_id = %s", sql)
        self.assertIn("picked_id IS NULL", sql)
        self.assertEqual(args[-2:], (41, 7))

    def test_no_real_row_id_means_no_photo_file(self):
        db = DB(first_user=7)
        cur_cls = Cur.__init__

        def junk_id(self, db_, dictionary=False):
            cur_cls(self, db_, dictionary)
            self.lastrowid = object()                                         # what a mocked connection hands back
        with mock.patch.object(Cur, "__init__", junk_id):
            sh.log_scan(db, 7, DATA, 900, (png(), "png"))
        self.assertFalse(os.path.isdir(sh.PHOTO_DIR) and os.listdir(sh.PHOTO_DIR))

    def test_cleanup_removes_old_rows_and_photos(self):
        os.makedirs(sh.PHOTO_DIR)
        old, fresh, orphan = (os.path.join(sh.PHOTO_DIR, n) for n in ("5.jpg", "6.jpg", "99.jpg"))
        labels = os.path.join(sh.PHOTO_DIR, "labels.json")                    # the training export is not a scan photo: never swept
        for f in (old, fresh, orphan, labels):
            with open(f, "wb") as fh:
                fh.write(b"x")
        long_ago = time.time() - 100 * 86400
        os.utime(orphan, (long_ago, long_ago))
        os.utime(labels, (long_ago, long_ago))                                # a photo whose row is already gone
        db = DB()
        db.old_ids = [5]
        rows, photos = sh.cleanup(db)
        self.assertEqual((rows, photos), (1, 2))
        self.assertEqual(sorted(os.listdir(sh.PHOTO_DIR)), ["6.jpg", "labels.json"])
        self.assertTrue(any("DELETE FROM scan_log" in s for s, _ in db.sql))

    def test_miss_means_picked_something_else_or_unsure_and_nothing_picked(self):
        import datetime
        base = {"created_at": datetime.datetime(2026, 12, 4, 12), "username": "a", "how": "image", "read_text": None, "slab_company": None,
                "slab_grade": None, "slab_cert": None, "best_match": None, "took_ms": 1, "has_photo": 0, "picked_action": None}
        top = '[["pt-1", 80]]'
        db = DB()
        db.scan_rows = [dict(base, id=1, top_matches=top, confident=1, picked_id=None),            # fine, nothing picked
                        dict(base, id=2, top_matches=top, confident=1, picked_id="pt-1"),           # picked our #1
                        dict(base, id=3, top_matches=top, confident=1, picked_id="pt-9"),           # picked something else
                        dict(base, id=4, top_matches=top, confident=0, picked_id=None)]             # unsure and left
        got = {r["id"]: r["miss"] for r in sh.recent(db)}
        self.assertEqual(got, {1: False, 2: False, 3: True, 4: True})
        self.assertEqual([r["id"] for r in sh.recent(db, misses_only=True)], [3, 4])


class RouteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        for p in (mock.patch.object(sh, "PHOTO_DIR", os.path.join(self.dir.name, "photos")), mock.patch.dict(os.environ, {"SCAN_OWNER_IDS": ""})):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.dir.cleanup)

    def client(self, db, uid=7):
        c = self.app.app.test_client()
        user = self.app.User(uid, "tester", "t@example.com")
        self._patches = [mock.patch.object(self.app.mysql.connector, "connect", return_value=db),
                         mock.patch.object(self.app, "load_user", return_value=user)]
        for p in self._patches:
            p.start()
            self.addCleanup(p.stop)
        with c.session_transaction() as s:
            s["_user_id"] = str(uid)
            s["_fresh"] = True
        return c

    def scan(self, c):
        with mock.patch.object(self.app.scanner_ocr, "scan_image", return_value=dict(DATA)):
            return c.post("/scan-card", data={"image": (io.BytesIO(png()), "p.png")}, content_type="multipart/form-data")

    def test_scan_returns_a_scan_id_and_logs_the_photo_for_the_owner_only(self):
        r = self.scan(self.client(DB(uid=7, first_user=7)))
        self.assertEqual(r.status_code, 200)
        body = r.get_json()
        self.assertEqual((body["scan_id"], body["scan_owner"], body["best_match"]), (41, True, "pt-1"))
        self.assertTrue(os.path.exists(os.path.join(sh.PHOTO_DIR, "41.png")))
        r2 = self.scan(self.client(DB(uid=8, first_user=7), uid=8))
        self.assertEqual(r2.get_json()["scan_owner"], False)
        self.assertEqual(os.listdir(sh.PHOTO_DIR), ["41.png"])                # the second user left no photo

    def test_a_broken_log_never_breaks_the_scan(self):
        r = self.scan(self.client(DB(uid=7, fail_insert=True)))               # e.g. migration 010 not run yet
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["best_match"], "pt-1")
        self.assertNotIn("scan_id", r.get_json())

    def test_add_to_collection_with_a_scan_id_records_the_pick(self):
        db = DB()
        c = self.client(db)
        r = c.post("/add-to-collection/5", json={"quantity": 1, "scan_id": 41})
        self.assertEqual(r.status_code, 200)
        picks = [a for s, a in db.sql if s.startswith("UPDATE scan_log SET picked_id")]
        self.assertEqual(picks[0][0], "pt-1")
        self.assertEqual(picks[0][1], "collection")
        db2 = DB()                                                            # without a scan id the add is exactly as before
        self.client(db2).post("/add-to-collection/5", json={"quantity": 1})
        self.assertFalse([1 for s, _ in db2.sql if "scan_log" in s])

    def test_admin_page_is_owner_only(self):
        self.assertEqual(self.client(DB(uid=8, first_user=7), uid=8).get("/admin/scans").status_code, 404)
        self.assertEqual(self.client(DB(uid=8, first_user=7), uid=8).get("/admin/scans/41/photo").status_code, 404)
        db = DB(uid=7, first_user=7)
        c = self.client(db)
        self.assertEqual(c.get("/admin/scans").status_code, 200)
        self.assertEqual(c.get("/admin/scans/41/photo").status_code, 404)     # no such photo yet
        self.scan(c)
        photo = c.get("/admin/scans/41/photo")
        self.assertEqual(photo.status_code, 200)
        photo.close()


class ExtraTest(unittest.TestCase):
    """More edge cases: odd answers, sealed and blurry scans, bad limits (no database needed)."""

    def test_summarize_never_raises_on_odd_data(self):
        for data in ({}, {"matches": None}, {"matches": ["x", 5, None]}, {"slab": None, "how": "weird"}, {"detected_name": 12345, "slab": {"cert": 99999999999999999999999}}):
            row = sh.summarize(data, 12.7)
            self.assertIn(row["how"], ("image", "text", "slab"))
            self.assertEqual(row["took_ms"], 12)
            json.loads(row["top_matches"])

    def test_how_is_slab_when_a_slab_was_read_and_text_when_unknown(self):
        self.assertEqual(sh.summarize({"slab": {"company": "PSA"}, "how": "image"}, 1)["how"], "slab")
        self.assertEqual(sh.summarize({"how": "magic"}, 1)["how"], "text")
        self.assertEqual(sh.summarize({"how": "image"}, 1)["how"], "image")

    def test_text_is_cut_to_the_column_size(self):
        row = sh.summarize({"detected_name": "x" * 500, "slab": {"cert": "9" * 50}}, 1)
        self.assertEqual(len(row["read_text"]), 200)
        self.assertEqual(len(row["slab_cert"]), 20)

    def test_only_five_matches_are_kept(self):
        row = sh.summarize({"matches": [{"poketrace_id": str(i), "match_score": 0.5} for i in range(9)]}, 1)
        self.assertEqual(len(json.loads(row["top_matches"])), 5)

    def test_confident_rules(self):
        self.assertEqual(sh.summarize({"best_match": "a"}, 1)["confident"], 1)
        self.assertEqual(sh.summarize({"unsure": True}, 1)["confident"], 0)
        self.assertEqual(sh.summarize({"unsure": False}, 1)["confident"], 1)
        self.assertEqual(sh.summarize({"confident": True}, 1)["confident"], 1)
        self.assertEqual(sh.summarize({}, 1)["confident"], 0)

    def test_photo_route_only_takes_whole_numbers(self):
        c = load_app().app.test_client()
        for bad in ("../x", "1.5", "a", "..%2F..%2Fetc%2Fpasswd"):
            self.assertEqual(c.get(f"/admin/scans/{bad}/photo").status_code, 404)


if __name__ == "__main__":
    unittest.main()
