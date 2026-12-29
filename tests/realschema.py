"""A throwaway database that starts from the REAL schema: db/schema.sql, then every file in db/migrations in order (the way the live database was built).
Hand-typed tables hid a bug once (a "new" trades column that already existed). Use this instead of CREATE TABLE in tests.
   load(cfg, upto=None, skip=())  -> list of what was applied; upto = last migration number to apply (None = all)."""
import os
import re

import mysql.connector

ALREADY = (1050, 1060, 1061, 1091)        # table exists, duplicate column, duplicate key, cannot drop
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def statements(path):
    with open(path) as f:
        sql = f.read()
    sql = "\n".join(re.sub(r"--.*$", "", line) for line in sql.splitlines())
    return [s.strip() for s in sql.split(";") if s.strip()]


def migration_files():
    d = os.path.join(ROOT, "db", "migrations")
    return sorted(f for f in os.listdir(d) if f.endswith(".sql"))


def load(cfg, upto=None, skip=()):
    c = mysql.connector.connect(**cfg)
    cur = c.cursor()
    cur.execute("SET FOREIGN_KEY_CHECKS = 0")
    applied, already = [], []
    load.already = already
    for name in ["schema.sql"] + migration_files():
        if name != "schema.sql":
            num = int(name.split("_")[0])
            if (upto is not None and num > upto) or num in skip:
                continue
        path = os.path.join(ROOT, "db", name if name == "schema.sql" else os.path.join("migrations", name))
        for st in statements(path):
            if re.match(r"(?is)^(use|create database|drop database)\b", st):
                continue
            try:
                cur.execute(st)
            except mysql.connector.Error as e:
                if e.errno in ALREADY:                  # db/schema.sql is a dump taken after some migrations ran: what is already there is fine
                    already.append(f"{name}: {e.msg}")
                    continue
                raise
        applied.append(name)
    cur.execute("SET FOREIGN_KEY_CHECKS = 1")
    c.commit()
    c.close()
    return applied
