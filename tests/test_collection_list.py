"""GET /collection sends each card's PokeTrace id (so the card page link works for cards not on the watchlist). Fake database."""
import unittest
from unittest import mock

from appload import load_app

ROW = {"collection_id": 5, "quantity": 2, "price_paid": 10.0, "priority": 0, "card_condition": "NEAR_MINT", "date_added": None,
       "product_id": 9, "poketrace_id": "abc-123", "name": "Pikachu", "set_name": "Base", "image_url": "u", "current_price": 20.0}


class Cur:
    def __init__(self, db):
        self.db = db

    def execute(self, sql, args=()):
        self.db.sql.append(sql)
        if "FROM users" in sql:
            self.db.rows = [{"id": 7, "username": "tester", "email": "t@example.com"}]
        else:
            self.db.rows = [dict(ROW)] if "FROM collection c" in sql else [{"IS_NULLABLE": "YES", "n": 1, "COUNT(*)": 1}]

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


class CollectionListTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def test_query_asks_for_the_poketrace_id_and_it_is_sent(self):
        db = DB()
        client = self.app.app.test_client()
        user = self.app.User(7, "tester", "t@example.com")
        with mock.patch.object(self.app.mysql.connector, "connect", return_value=db), \
             mock.patch.object(self.app, "load_user", return_value=user), \
             mock.patch.object(self.app, "value_item", lambda item, honest: None):
            with client.session_transaction() as s:
                s["_user_id"] = "7"
                s["_fresh"] = True
            r = client.get("/collection")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True)[:200])
        self.assertTrue(any("p.poketrace_id" in q for q in db.sql if "FROM collection c" in q))
        items = r.get_json()["items"] if "items" in (r.get_json() or {}) else r.get_json()["cards"]
        self.assertEqual(items[0]["poketrace_id"], "abc-123")
        self.assertEqual(items[0]["product_id"], 9)


if __name__ == "__main__":
    unittest.main()
