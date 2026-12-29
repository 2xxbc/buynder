"""Tiny certain fixes from the bug hunt (list 4): the slow legacy-price subquery, the Discord post with no timeout, the database connect with no timeout."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402


class SmallFixes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = load_app()

    def test_legacy_price_uses_the_product_index(self):
        class Cur:
            def __init__(self, rows): self.rows = rows
            def execute(self, sql): self.sql = sql
            def fetchall(self): return self.rows
        self.app._PH_HINT.clear()
        self.assertEqual(self.app.price_history_hint(Cur([{"Key_name": "product_id"}])), " FORCE INDEX (product_id)")
        sql = self.app.LEGACY_PRICE_SQL.format(p="p.id", hint=" FORCE INDEX (product_id)")
        self.assertIn("price_history FORCE INDEX (product_id) WHERE product_id = p.id ORDER BY recorded_at DESC LIMIT 1", sql)
        self.app._PH_HINT.clear()
        self.assertEqual(self.app.price_history_hint(Cur([])), "")          # the index has another name: no hint, no error
        self.app._PH_HINT.clear()

    def test_hint_is_skipped_when_the_check_fails(self):
        class Boom:
            def execute(self, sql): raise RuntimeError("no table")
        self.app._PH_HINT.clear()
        self.assertEqual(self.app.price_history_hint(Boom()), "")
        self.assertNotIn("v", self.app._PH_HINT)

    def test_discord_post_has_a_timeout(self):
        with mock.patch.object(self.app, "DISCORD_WEBHOOK_URL", "https://example.invalid/hook"), \
                mock.patch.object(self.app.requests, "post", return_value=mock.Mock(status_code=204)) as post:
            self.assertTrue(self.app.send_discord_alert("t", "d"))
        self.assertEqual(post.call_args.kwargs.get("timeout"), 10)

    def test_database_connect_has_a_timeout(self):
        self.assertEqual(self.app.db_config.get("connection_timeout"), 5)


if __name__ == "__main__":
    unittest.main()
