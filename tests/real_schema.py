"""A throwaway MySQL with the REAL schema (db/schema.sql + every migration), for tests that must behave like the live database.
    DB = real_schema.Db();  setUpModule: DB.up();  tearDownModule: DB.down();  DB.q("SELECT ...", args)  DB.cfg"""
import os
import re

import mysql.connector

from tempdb import TempDb

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def stmts(path):
    with open(path) as f:
        sql = f.read()
    sql = "\n".join(re.sub(r"--.*$", "", line) for line in sql.splitlines())
    sql = re.sub(r"/\*.*?\*/", "", sql, flags=re.S)
    return [s.strip() for s in sql.split(";") if s.strip()]


class Db:
    def __init__(self):
        self.tmp = TempDb()
        self.cfg = None

    def up(self):
        self.cfg = self.tmp.start()
        if self.cfg is None:
            return
        c = mysql.connector.connect(**self.cfg)
        cur = c.cursor()
        cur.execute("SET FOREIGN_KEY_CHECKS=0")
        for p in [ROOT + "/db/schema.sql"] + [ROOT + "/db/migrations/" + f for f in sorted(os.listdir(ROOT + "/db/migrations"))]:
            for s in stmts(p):
                try:
                    cur.execute(s)
                except mysql.connector.Error:
                    pass      # a few dump lines (SET, prepared statements, columns the dump already has)
        c.commit()
        c.close()

    def down(self):
        self.tmp.stop()

    def q(self, sql, args=()):
        c = mysql.connector.connect(**self.cfg)
        cur = c.cursor(dictionary=True)
        cur.execute(sql, args)
        rows = cur.fetchall() if cur.description else []
        c.commit()
        c.close()
        return rows
