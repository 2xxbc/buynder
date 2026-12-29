"""GET /sold and GET /portfolio send each card's PokeTrace id (so Sold rows and the biggest gainer/loser can link to the card page). Fake database."""
import unittest
from unittest import mock

from appload import load_app

SOLD = {"sold_id": 1, "sale_price": 25.0, "platform": "x", "notes": None, "sold_at": None, "product_id": 9, "poketrace_id": "abc-123",
        "name": "Pikachu", "set_name": "Base", "image_url": "u"}
COLL = {"collection_id": 5, "quantity": 1, "price_paid": 10.0, "card_condition": "NEAR_MINT", "current_price": 20.0, "product_id": 9}
TREND_UP = {"product_id": 9, "poketrace_id": "abc-123", "name": "Pikachu", "set_name": "Base", "image_url": "u", "current_price": 20.0, "first_price": 10.0}
TREND_DOWN = {"product_id": 10, "poketrace_id": "def-456", "name": "Eevee", "set_name": "Jungle", "image_url": "u", "current_price": 5.0, "first_price": 10.0}


class Cur:
    def __init__(self, db):
        self.db = db

    def execute(self, sql, args=()):
        self.db.sql.append(sql)
        if "FROM users" in sql:
            rows = [{"id": 7, "username": "tester", "email": "t@example.com"}]
        elif "FROM sold s" in sql and "JOIN products" in sql:
            rows = [dict(SOLD)]
        elif "FROM sold s" in sql:
            rows = [{"sale_price": 25.0, "price_paid": 10.0}]
        elif "FROM products p" in sql and "first_price" in sql:
            rows = [dict(TREND_UP), dict(TREND_DOWN)]
        elif "FROM collection c" in sql:
            rows = [dict(COLL)]
        else:
            rows = [{"IS_NULLABLE": "YES", "n": 1, "COUNT(*)": 1}]
        self.db.rows = rows

    def fetchall(self):
        return self.db.rows

    def fetchone(self):
        return self.db.rows[0] if self.db.rows else (1,)

    def close(self):
        pass


class DB:
    def __init__(self):
        self.sql, self.rows = [], []

    def cursor(self, dictionary=False, buffered=False):
        return Cur(self)

    def close(self):
        pass


class IdsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def get(self, path):
        db = DB()
        client = self.app.app.test_client()
        with mock.patch.object(self.app.mysql.connector, "connect", return_value=db), \
             mock.patch.object(self.app, "value_item", lambda item, honest: None):
            with client.session_transaction() as s:
                s["_user_id"] = "7"
                s["_fresh"] = True
            return client.get(path), db

    def test_sold_rows_carry_the_ids(self):
        r, db = self.get("/sold")
        self.assertEqual(r.status_code, 200)
        item = r.get_json()["items"][0]
        self.assertEqual((item["poketrace_id"], item["product_id"]), ("abc-123", 9))
        self.assertTrue(any("p.poketrace_id" in q for q in db.sql if "FROM sold s" in q))

    def test_portfolio_gainer_and_loser_carry_the_id(self):
        r, db = self.get("/portfolio")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:200])
        data = r.get_json()
        self.assertEqual(data["biggest_gainer"]["poketrace_id"], "abc-123")
        self.assertEqual(data["biggest_loser"]["poketrace_id"], "def-456")
        self.assertEqual(data["biggest_loser"]["product_id"], 10)


if __name__ == "__main__":
    unittest.main()
