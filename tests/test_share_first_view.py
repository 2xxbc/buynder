"""A guest opening a share link as the very first thing a server worker does (before anyone has loaded the collection page) used to get
"Something went wrong": the page asked "can price paid be empty?" while the collection rows were still being read on the same cursor
("Unread result found"). Real MySQL with the real schema (db/schema.sql + migrations), because a fake cursor cannot show it."""
import os
import re
import sys
import unittest
from unittest import mock

import bcrypt
import mysql.connector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402
from tempdb import TempDb  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = TempDb()
CFG = None


def stmts(path):
    with open(path) as f:
        sql = f.read()
    sql = "\n".join(re.sub(r"--.*$", "", line) for line in sql.splitlines())
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
    return [s.strip() for s in sql.split(";") if s.strip()]


def setUpModule():
    global CFG
    CFG = DB.start()
    if CFG is None:
        return
    c = mysql.connector.connect(**CFG)
    cur = c.cursor()
    cur.execute("SET FOREIGN_KEY_CHECKS=0")
    for p in [ROOT + "/db/schema.sql"] + [ROOT + "/db/migrations/" + f for f in sorted(os.listdir(ROOT + "/db/migrations"))]:
        for s in stmts(p):
            try:
                cur.execute(s)
            except mysql.connector.Error:
                pass
    c.commit()
    c.close()


def tearDownModule():
    DB.stop()


def q(sql, args=()):
    c = mysql.connector.connect(**CFG)
    cur = c.cursor(dictionary=True)
    cur.execute(sql, args)
    rows = cur.fetchall() if cur.description else []
    c.commit()
    c.close()
    return rows


class ShareFirstViewTest(unittest.TestCase):
    def test_guest_view_works_before_the_price_paid_answer_is_cached(self):
        if CFG is None:
            self.skipTest("mysqld is not installed")
        app = load_app()
        app.db_config.clear()
        app.db_config.update(CFG)
        h = bcrypt.hashpw(b"pw-123456", bcrypt.gensalt(4)).decode()
        q("INSERT INTO users (id, username, email, password_hash) VALUES (1, 'ann', 'a@x.com', %s)", (h,))
        q("INSERT INTO products (id, user_id, on_watchlist, name, set_name, poketrace_id) VALUES (10, 1, 0, 'Annmon', 'Set', 'pt-ann')")
        q("INSERT INTO collection (id, user_id, product_id, quantity, price_paid) VALUES (20, 1, 10, 2, 5.00)")
        user = app.User(1, "ann", "a@x.com")
        with mock.patch.object(app, "load_user", side_effect=lambda uid: user):
            owner = app.app.test_client()
            with owner.session_transaction() as s:
                s["_user_id"] = "1"
                s["_fresh"] = True
            r = owner.post("/create-share", json={"label": "t", "expires": "never", "include_collection": True, "show_paid": False})
            self.assertEqual(r.status_code, 200, r.get_json())
            token = (r.get_json().get("url") or r.get_json().get("token")).rstrip("/").split("/")[-1]
            app._PAID_NULLABLE = False                      # a fresh worker: nobody has asked yet
            g = app.app.test_client().get(f"/shared/{token}")
            self.assertEqual(g.status_code, 200, g.get_data(as_text=True))
            self.assertIn("Annmon", g.get_data(as_text=True))
            self.assertNotIn("price_paid", g.get_data(as_text=True).replace('"price_paid": null', ""))


if __name__ == "__main__":
    unittest.main()
