"""sealed_routes.py (search, product page, holdings with profit and loss) with a small fake database in its own tiny Flask app."""
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from flask import Flask
from flask_login import LoginManager, UserMixin

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sealed_routes as sr  # noqa: E402


class U(UserMixin):
    def __init__(self, uid):
        self.id = uid


def product(i, name, price, sales=50, kind="booster_box", set_slug="me06", set_name="ME06: Delta Reign"):
    return {"id": i, "name": name, "set_slug": set_slug, "set_name": set_name, "family": kind, "image_url": "u", "price": price,
            "avg7d": price and price * 1.1, "avg30d": price and price * 1.25, "sale_count": sales, "price_source": "tcgplayer" if price else None}


class State:
    def __init__(self, ready=True):
        self.ready = ready
        self.products = [product(1, "Delta Reign Booster Box", 200.0), product(2, "Delta Reign Elite Trainer Box", 80.0, 5, "elite_trainer_box"),
                         product(3, "Delta Reign Half Booster Box", None, 0, "half_booster_box"),
                         product(4, "Other Set Tin", 20.0, 9, "tin", "other", "Other")]
        self.history = [{"sealed_id": 1, "day": date.today() - timedelta(days=d), "price": 200 - d} for d in (2, 1, 0)]
        self.holdings, self.next = [], 1


class Cur:
    def __init__(self, st):
        self.st, self.rows, self.rowcount, self.lastrowid = st, [], 0, 0

    def execute(self, sql, a=()):
        st, q = self.st, " ".join(sql.split())
        a = list(a)
        self.rows, self.rowcount = [], 0
        if "information_schema.tables" in q:
            self.rows = [{"n": 3 if st.ready else 0}]
        elif q.startswith("SELECT id, name, set_slug") and "WHERE id" in q:
            self.rows = [p for p in st.products if p["id"] == a[0]]
        elif q.startswith("SELECT id, name, set_slug"):
            rows, i = st.products, 0
            words = q.count("LOWER(name) LIKE")
            for _ in range(words):
                w = a[i].strip("%")
                i += 2
                rows = [p for p in rows if w in p["name"].lower() or w in p["set_name"].lower()]
            if "set_slug = %s" in q:
                rows = [p for p in rows if p["set_slug"] == a[i]]
                i += 1
            if "family = %s" in q:
                rows = [p for p in rows if p["family"] == a[i]]
            self.rows = sorted(rows, key=lambda p: (p["price"] is None, -p["sale_count"]))
        elif q.startswith("SELECT day, price FROM sealed_price_history"):
            self.rows = [h for h in st.history if h["sealed_id"] == a[0]]
        elif q.startswith("SELECT h.id"):
            by_id = {p["id"]: p for p in st.products}
            self.rows = [dict(h, **{k: by_id[h["sealed_id"]][k] for k in ("name", "set_name", "family", "image_url", "price")})
                         for h in st.holdings if h["user_id"] == a[0]]
        elif q.startswith("SELECT id FROM sealed_products"):
            self.rows = [p for p in st.products if p["id"] == a[0]]
        elif q.startswith("SELECT id FROM sealed_holdings"):
            self.rows = [h for h in st.holdings if h["id"] == a[0] and h["user_id"] == a[1]]
        elif q.startswith("INSERT INTO sealed_holdings"):
            st.holdings.append({"id": st.next, "user_id": a[0], "sealed_id": a[1], "quantity": a[2], "price_paid": a[3], "date_added": datetime.now()})
            self.lastrowid, st.next = st.next, st.next + 1
        elif q.startswith("UPDATE sealed_holdings"):
            hid, uid = a[-2], a[-1]
            for h in st.holdings:
                if h["id"] == hid and h["user_id"] == uid:
                    cols = [c.split(" = ")[0] for c in q.split("SET ")[1].split(" WHERE")[0].split(", ")]
                    h.update(dict(zip(cols, a[:-2])))
        elif q.startswith("DELETE FROM sealed_holdings"):
            before = len(st.holdings)
            st.holdings = [h for h in st.holdings if not (h["id"] == a[0] and h["user_id"] == a[1])]
            self.rowcount = before - len(st.holdings)

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return self.rows


class Conn:
    def __init__(self, st):
        self.st = st

    def cursor(self, dictionary=False, buffered=False):
        return Cur(self.st)

    def commit(self): pass
    def rollback(self): pass
    def close(self): pass


def parse_paid(raw):
    if raw is None or raw == "":
        return None, None
    try:
        v = round(float(raw), 2)
    except (TypeError, ValueError):
        return None, "Price paid must be a number"
    return (None, "Price paid must be between $0 and $1,000,000") if v < 0 else (v, None)


class Base(unittest.TestCase):
    def setUp(self):
        self.st = State()
        self.app = Flask(__name__)
        self.app.secret_key = "x"
        lm = LoginManager(self.app)
        lm.user_loader(lambda uid: U(int(uid)))

        @lm.unauthorized_handler
        def no():
            return {"error": "Not authenticated"}, 401
        limiter = mock.MagicMock()
        limiter.limit.side_effect = lambda rule: (lambda fn: fn)
        sr.ctx.clear()
        for rule in list(self.app.url_map.iter_rules()):
            pass
        sr.init_app(self.app, db_config={}, limiter=limiter, server_error=lambda n: "Something went wrong", parse_paid=parse_paid)
        p = mock.patch.object(sr.mysql.connector, "connect", side_effect=lambda **k: Conn(self.st))
        p.start()
        self.addCleanup(p.stop)
        self.c = self.app.test_client()

    def login(self, uid=1):
        with self.c.session_transaction() as s:
            s["_user_id"], s["_fresh"] = str(uid), True


class SearchTest(Base):
    def test_search_by_words_ranks_priced_first(self):
        r = self.c.get("/sealed/search?q=delta+reign").get_json()
        self.assertEqual([p["id"] for p in r["results"]], [1, 2, 3])        # unpriced last
        self.assertTrue(r["results"][1]["low_data"])                         # 5 sales
        self.assertIsNone(r["results"][2]["price"])

    def test_search_filters(self):
        self.assertEqual([p["id"] for p in self.c.get("/sealed/search?kind=tin").get_json()["results"]], [4])
        self.assertEqual([p["id"] for p in self.c.get("/sealed/search?set=other").get_json()["results"]], [4])
        self.assertEqual(self.c.get("/sealed/search?q=zzz").get_json()["results"], [])

    def test_not_ready(self):
        self.st.ready = False
        self.assertEqual(self.c.get("/sealed/search?q=x").get_json(), {"available": False, "results": []})
        self.assertEqual(self.c.get("/sealed/1").status_code, 503)


class ProductTest(Base):
    def test_product_with_history_and_change(self):
        r = self.c.get("/sealed/1").get_json()
        self.assertEqual(r["product"]["name"], "Delta Reign Booster Box")
        self.assertEqual(len(r["history"]), 3)
        self.assertEqual(r["product"]["change7d_pct"], round((200 - 220) / 220 * 100, 1))

    def test_unpriced_product_has_no_change(self):
        p = self.c.get("/sealed/3").get_json()["product"]
        self.assertEqual((p["price"], p["change7d_pct"]), (None, None))

    def test_missing(self):
        self.assertEqual(self.c.get("/sealed/99").status_code, 404)


class HoldingsTest(Base):
    def test_login_needed(self):
        self.assertEqual(self.c.get("/sealed/holdings").status_code, 401)
        self.assertEqual(self.c.post("/sealed/holdings", json={"sealed_id": 1}).status_code, 401)

    def test_add_list_pnl(self):
        self.login()
        self.assertTrue(self.c.post("/sealed/holdings", json={"sealed_id": 1, "quantity": 2, "price_paid": 150}).get_json()["success"])
        self.c.post("/sealed/holdings", json={"sealed_id": 2, "quantity": 1})            # price paid unknown
        self.c.post("/sealed/holdings", json={"sealed_id": 3, "quantity": 1, "price_paid": 10})   # no price now
        r = self.c.get("/sealed/holdings").get_json()
        by = {i["sealed_id"]: i for i in r["items"]}
        self.assertEqual((by[1]["total_paid"], by[1]["total_value"], by[1]["profit_loss"]), (300.0, 400.0, 100.0))
        self.assertIsNone(by[2]["profit_loss"])
        self.assertIsNone(by[3]["profit_loss"])
        s = r["stats"]
        self.assertEqual((s["total_paid"], s["total_value"], s["unrealized_pnl"], s["unpriced_count"], s["no_price_count"]),
                         (310.0, 480.0, 100.0, 1, 1))

    def test_only_my_holdings(self):
        self.login(1)
        self.c.post("/sealed/holdings", json={"sealed_id": 1})
        self.login(2)
        self.assertEqual(self.c.get("/sealed/holdings").get_json()["items"], [])
        self.assertEqual(self.c.delete("/sealed/holdings/1").status_code, 404)
        self.assertEqual(self.c.post("/sealed/holdings/1", json={"quantity": 5}).status_code, 404)

    def test_update_and_delete(self):
        self.login()
        hid = self.c.post("/sealed/holdings", json={"sealed_id": 1, "quantity": 1}).get_json()["id"]
        self.assertTrue(self.c.post(f"/sealed/holdings/{hid}", json={"quantity": 3, "price_paid": 100}).get_json()["success"])
        item = self.c.get("/sealed/holdings").get_json()["items"][0]
        self.assertEqual((item["quantity"], item["price_paid"]), (3, 100.0))
        self.assertTrue(self.c.delete(f"/sealed/holdings/{hid}").get_json()["success"])
        self.assertEqual(self.c.get("/sealed/holdings").get_json()["items"], [])

    def test_bad_input(self):
        self.login()
        for body in ({"sealed_id": 1, "quantity": 0}, {"sealed_id": 1, "quantity": "x"}, {"sealed_id": 1, "price_paid": "abc"},
                     {"sealed_id": 1, "price_paid": -5}, {}, {"sealed_id": "nope"}):
            self.assertEqual(self.c.post("/sealed/holdings", json=body).status_code, 400, body)
        self.assertEqual(self.c.post("/sealed/holdings", json={"sealed_id": 99}).status_code, 404)
        self.assertEqual(self.c.post("/sealed/holdings/1", json={}).status_code, 400)

    def test_not_ready(self):
        self.login()
        self.st.ready = False
        self.assertFalse(self.c.get("/sealed/holdings").get_json()["available"])
        self.assertEqual(self.c.post("/sealed/holdings", json={"sealed_id": 1}).status_code, 503)


if __name__ == "__main__":
    unittest.main()
