"""Price alerts are OFF unless ALERTS_ENABLED=true: routes answer 'not switched on', /me says so, the engine and the
Discord bot refuse to run. A fake user and database; nothing is sent anywhere."""
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Cur:
    def __init__(self):
        self.rows = []

    def execute(self, sql, args=()):
        self.rows = [{"id": 7, "username": "tester", "email": "t@example.com", "n": 0, "dm_problem": None}] if "FROM users" in sql else [{"n": 0}]

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return []

    def close(self):
        pass


class Conn:
    def cursor(self, **kw):
        return Cur()

    def commit(self): pass
    def close(self): pass


class AlertSwitchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()

    def client(self):
        c = self.m.app.test_client()
        with c.session_transaction() as s:
            s["_user_id"], s["_fresh"] = "7", True
        return c

    def get(self, path, method="get", **kw):
        with mock.patch.object(self.m.mysql.connector, "connect", return_value=Conn()):
            return getattr(self.client(), method)(path, **kw)

    def test_off_by_default(self):
        with mock.patch.dict(os.environ, {"ALERTS_ENABLED": "false"}):
            self.assertEqual(self.get("/alerts").get_json(), {"alerts": [], "ready": False, "max": 0})
            self.assertEqual(self.get("/alerts/5").get_json()["ready"], False)
            for method, path in (("get", "/alert-settings"), ("post", "/create-alert/5"), ("delete", "/delete-alert/1"),
                                 ("get", "/discord/link"), ("post", "/alerts/retry-discord")):
                self.assertEqual(self.get(path, method).status_code, 503, path)
            user = self.get("/me").get_json()["user"]
            self.assertEqual((user["alerts_enabled"], user["alerts_problem"]), (False, None))

    def test_unset_means_off(self):
        env = {k: v for k, v in os.environ.items() if k != "ALERTS_ENABLED"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(self.get("/alert-settings").status_code, 503)

    def test_on_reaches_the_real_routes(self):
        with mock.patch.dict(os.environ, {"ALERTS_ENABLED": "true"}):
            self.assertTrue(self.get("/me").get_json()["user"]["alerts_enabled"])
            r = self.get("/alerts")                           # tables don't exist in the fake: "ready: false" from the route itself
            self.assertEqual(r.status_code, 200)
            self.assertEqual(self.get("/alert-settings", "post", json={"delivery": "carrier pigeon"}).status_code, 503)  # no table yet

    def test_engine_and_bot_refuse_when_off(self):
        env = dict(os.environ, ALERTS_ENABLED="false", PYTHONPATH=ROOT)
        for script, args in (("alerts/engine.py", []), ("alerts/discord_bot.py", ["--once"])):
            out = subprocess.run([sys.executable, os.path.join(ROOT, script), *args], env=env, capture_output=True, text=True, timeout=60)
            self.assertIn("switched off", out.stdout + out.stderr, script)


if __name__ == "__main__":
    unittest.main()
