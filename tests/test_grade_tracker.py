"""My grade checks (migration 016, grade_tracker.py) on a throwaway MySQL: save numbers only, enter the real grade later, each person sees only their own,
edit and delete, the summary never mixes companies and says "too few" under 10 cards. Skips when mysqld is not installed."""
import os
import re
import sys
import unittest

import mysql.connector
from flask import Flask
from flask_login import LoginManager, UserMixin

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import grade_tracker as gt  # noqa: E402
import tempdb  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = tempdb.TempDb()
CFG = None


def setUpModule():
    global CFG
    CFG = DB.start()
    if CFG is None:
        raise unittest.SkipTest("mysqld is not installed")
    c = mysql.connector.connect(**CFG)
    cur = c.cursor()
    cur.execute("CREATE TABLE users (id INT AUTO_INCREMENT PRIMARY KEY, username VARCHAR(50))")
    cur.execute("INSERT INTO users (username) VALUES ('a'), ('b')")
    c.commit()
    c.close()


def tearDownModule():
    DB.stop()


def apply_migration():
    sql = open(os.path.join(ROOT, "db", "migrations", "016_grade_checks.sql")).read()
    sql = "\n".join(re.sub(r"--.*$", "", ln) for ln in sql.splitlines())
    c = mysql.connector.connect(**CFG)
    cur = c.cursor()
    for st in [s.strip() for s in sql.split(";") if s.strip()]:
        cur.execute(st)
    c.commit()
    c.close()


def drop_table():
    c = mysql.connector.connect(**CFG)
    c.cursor().execute("DROP TABLE IF EXISTS grade_checks")
    c.close()


class Limiter:
    def limit(self, rule):
        return lambda fn: fn


class U(UserMixin):
    def __init__(self, uid):
        self.id = int(uid)


def result(grade=8, rng=(7, 9), conf="medium", subs=(8, 9, 7, None)):
    return {"grade": grade, "range": list(rng), "confidence": conf,
            "subscores": {k: {"score": v, "text": "words", "steps": [1, 2]} for k, v in zip(gt.SUBS, subs)},
            "annotated": "data:image/jpeg;base64,AAAA", "asks": ["x"], "disclaimer": "d"}


class TrackerTest(unittest.TestCase):
    def setUp(self):
        drop_table()
        apply_migration()
        gt.ctx.clear()
        app = Flask(__name__)
        app.secret_key = "x"
        lm = LoginManager(app)
        lm.user_loader(lambda uid: U(uid))
        gt.init_app(app, db_config=CFG, limiter=Limiter(), server_error=lambda w: "error")
        self.app = app
        self.c = app.test_client()
        self.login(1)

    def login(self, uid):
        with self.c.session_transaction() as s:
            s["_user_id"] = str(uid)

    def save(self, **kw):
        body = {"card_name": "Absol ex", "set_name": "Team Magma vs Team Aqua", "result": result()}
        body.update(kw)
        return self.c.post("/grade-log", json=body)

    def rows(self):
        c = mysql.connector.connect(**CFG)
        cur = c.cursor(dictionary=True)
        cur.execute("SELECT * FROM grade_checks")
        out = cur.fetchall()
        c.close()
        return out

    def test_login_needed(self):
        with self.app.test_client() as anon:
            self.assertEqual(anon.get("/grade-log").status_code, 401)
            self.assertEqual(anon.post("/grade-log", json={}).status_code, 401)

    def test_save_keeps_numbers_only(self):
        r = self.save()
        self.assertEqual(r.status_code, 201)
        row = self.rows()[0]
        self.assertEqual((row["our_grade"], row["range_low"], row["range_high"], row["confidence"]), (8, 7, 9, "medium"))
        self.assertEqual((row["centering"], row["corners"], row["edges"], row["surface"]), (8, 9, 7, None))
        self.assertEqual(row["code_version"], gt.grade_combine.GRADING_VERSION)
        # no column can hold a picture or text of the result: the table has exactly these columns
        c = mysql.connector.connect(**CFG)
        cur = c.cursor()
        cur.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = 'grade_checks'")
        cols = dict(cur.fetchall())
        c.close()
        self.assertFalse([k for k, t in cols.items() if t in ("blob", "longblob", "mediumblob", "text", "longtext", "mediumtext")], cols)
        for v in row.values():
            self.assertNotIn("data:image", str(v))

    def test_a_picture_in_the_request_is_ignored_not_stored(self):
        res = result()
        res["annotated"] = "data:image/jpeg;base64," + "A" * 3000
        r = self.save(result=res, photo="data:image/png;base64,AAAA")
        self.assertIn(r.status_code, (201, 413))
        for row in self.rows():
            self.assertNotIn("data:image", str(row))

    def test_bad_numbers_and_names_are_refused(self):
        for bad in (dict(card_name=""), dict(card_name="x" * 121), dict(card_name=5), dict(result=None), dict(result=result(grade=11)), dict(result=result(grade=0)),
                    dict(result=result(grade=7.5)), dict(result=result(rng=(9, 7))), dict(result=result(conf="great")), dict(result=result(subs=(8, 9, 12, None))),
                    dict(result={**result(), "range": [1]}), dict(card_name="a\x00b")):
            self.assertEqual(self.save(**bad).status_code, 400, bad)
        self.assertEqual(self.rows(), [])

    def test_the_list_shows_my_entries_newest_first_and_only_mine(self):
        self.save(card_name="First", local_day="2026-12-20")
        self.save(card_name="Second")
        self.login(2)
        self.save(card_name="Someone else's")
        self.login(1)
        j = self.c.get("/grade-log").get_json()
        self.assertTrue(j["available"])
        self.assertEqual([e["card_name"] for e in j["entries"]][-1], "First")
        self.assertNotIn("Someone else's", [e["card_name"] for e in j["entries"]])
        self.assertEqual(len(j["entries"]), 2)

    def test_the_real_grade_can_be_entered_changed_and_cleared(self):
        eid = self.save().get_json()["id"]
        r = self.c.put(f"/grade-log/{eid}", json={"real_company": "PSA", "real_grade": 9})
        self.assertEqual(r.status_code, 200)
        e = r.get_json()["entry"]
        self.assertEqual((e["real_company"], e["real_grade"]), ("PSA", 9.0))
        self.assertIsNotNone(e["real_on"])
        e = self.c.put(f"/grade-log/{eid}", json={"real_company": "BGS", "real_grade": 9.5}).get_json()["entry"]
        self.assertEqual((e["real_company"], e["real_grade"]), ("BGS", 9.5))
        e = self.c.put(f"/grade-log/{eid}", json={"real_company": None, "real_grade": None}).get_json()["entry"]
        self.assertEqual((e["real_company"], e["real_grade"], e["real_on"]), (None, None, None))

    def test_bad_real_grades_are_refused(self):
        eid = self.save().get_json()["id"]
        for bad in ({"real_company": "PSA", "real_grade": 0.5}, {"real_company": "PSA", "real_grade": 11}, {"real_company": "PSA", "real_grade": 9.3},
                    {"real_company": "PSA", "real_grade": "x"}, {"real_company": "PSA", "real_grade": True}, {"real_company": "psa", "real_grade": 9},
                    {"real_company": "PSA"}, {"real_grade": 9}, {"card_name": ""}, {}):
            self.assertEqual(self.c.put(f"/grade-log/{eid}", json=bad).status_code, 400, bad)

    def test_edit_the_card_name_and_delete(self):
        eid = self.save().get_json()["id"]
        e = self.c.put(f"/grade-log/{eid}", json={"card_name": "Absol", "set_name": ""}).get_json()["entry"]
        self.assertEqual((e["card_name"], e["set_name"]), ("Absol", None))
        self.assertEqual(self.c.delete(f"/grade-log/{eid}").status_code, 200)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.c.delete(f"/grade-log/{eid}").status_code, 404)

    def test_nobody_can_touch_someone_elses_entry(self):
        eid = self.save().get_json()["id"]
        self.login(2)
        self.assertEqual(self.c.put(f"/grade-log/{eid}", json={"real_company": "PSA", "real_grade": 10}).status_code, 404)
        self.assertEqual(self.c.delete(f"/grade-log/{eid}").status_code, 404)
        self.assertEqual(len(self.rows()), 1)
        self.assertIsNone(self.rows()[0]["real_grade"])

    def test_without_the_table_it_is_hidden_not_broken(self):
        drop_table()
        self.assertEqual(self.c.get("/grade-log").get_json()["available"], False)
        self.assertEqual(self.save().status_code, 503)
        self.assertEqual(self.c.put("/grade-log/1", json={"card_name": "x"}).status_code, 503)
        self.assertEqual(self.c.delete("/grade-log/1").status_code, 503)

    def test_the_local_day_is_used_only_within_a_day_of_ours(self):
        from datetime import timedelta
        today = gt.utcnow().date()
        self.save(local_day=(today + timedelta(days=1)).isoformat())
        self.save(local_day=(today - timedelta(days=40)).isoformat())
        self.save(local_day="not a date")
        days = sorted(r["checked_on"] for r in self.rows())
        self.assertEqual(days, [today, today, today + timedelta(days=1)])

    def test_the_list_is_capped(self):
        old = gt.MAX_ENTRIES
        gt.MAX_ENTRIES = 3
        try:
            for _ in range(3):
                self.assertEqual(self.save().status_code, 201)
            self.assertEqual(self.save().status_code, 400)
        finally:
            gt.MAX_ENTRIES = old

    def test_deleting_the_account_row_takes_the_entries_with_it(self):
        self.save()
        c = mysql.connector.connect(**CFG)
        c.cursor().execute("DELETE FROM users WHERE id = 1")
        c.commit()
        c.close()
        self.assertEqual(self.rows(), [])
        c = mysql.connector.connect(**CFG)
        c.cursor().execute("INSERT INTO users (id, username) VALUES (1, 'a')")
        c.commit()
        c.close()


class SummaryTest(unittest.TestCase):
    @staticmethod
    def e(ours, company, real):
        return {"our_grade": ours, "real_company": company, "real_grade": real}

    def test_nothing_entered_means_no_summary(self):
        self.assertEqual(gt.summarize([self.e(8, None, None)]), {})

    def test_exact_and_within_one_by_company(self):
        rows = [self.e(8, "PSA", 8.0), self.e(8, "PSA", 9.0), self.e(8, "PSA", 6.0), self.e(9, "PSA", 9.5), self.e(7, "PSA", 8.0)]
        s = gt.summarize(rows)["PSA"]
        self.assertEqual((s["cards"], s["exact"], s["within_one"]), (5, 1, 4))

    def test_companies_are_never_mixed(self):
        rows = [self.e(8, "PSA", 8.0)] * 6 + [self.e(8, "CGC", 9.0)] * 3
        s = gt.summarize(rows)
        self.assertEqual((s["PSA"]["cards"], s["PSA"]["exact"]), (6, 6))
        self.assertEqual((s["CGC"]["cards"], s["CGC"]["exact"], s["CGC"]["within_one"]), (3, 0, 3))
        self.assertNotIn("OTHER", s)

    def test_under_ten_cards_is_too_few_to_judge(self):
        self.assertTrue(gt.summarize([self.e(8, "PSA", 8.0)] * 9)["PSA"]["too_few"])
        self.assertFalse(gt.summarize([self.e(8, "PSA", 8.0)] * 10)["PSA"]["too_few"])


if __name__ == "__main__":
    unittest.main()
