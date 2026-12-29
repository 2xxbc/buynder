"""The low PokeTrace requests DM (pt_alert). Nothing here talks to Discord or PokeTrace: the sender is a fake, or
Discord is a tiny server on this computer."""
import json
import multiprocessing
import os
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import pt_alert  # noqa: E402

DAY = datetime(2026, 12, 29, 15, 0, tzinfo=timezone.utc)


class Reply:
    def __init__(self, remaining=None, status=200, **headers):
        self.status_code = status
        self.headers = dict(headers)
        if remaining is not None:
            self.headers["x-ratelimit-remaining"] = remaining


def race(state_dir, out, barrier):
    """One of two processes that see a low count at the same moment."""
    def sender(text):
        with open(out, "a") as f:
            f.write("sent\n")
    barrier.wait()
    pt_alert.alert(499, now=DAY, sender=sender, state_dir=state_dir)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.sent = tmp.name, []
        for p in (mock.patch.object(pt_alert, "STATE_DIR", self.dir), mock.patch.object(pt_alert, "_next_look", 0.0),
                  mock.patch.object(pt_alert, "send_dm", self.sent.append)):
            p.start()
            self.addCleanup(p.stop)

    def note(self, reply):
        pt_alert._next_look = 0.0
        thread = pt_alert.note(reply)
        if thread:
            thread.join(5)
        return thread


class Threshold(Base):
    def test_501_and_500_say_nothing(self):
        self.assertIsNone(self.note(Reply("501")))
        self.assertIsNone(self.note(Reply("500")))
        self.assertEqual(self.sent, [])

    def test_499_sends_one_message(self):
        self.note(Reply("499"))
        self.note(Reply("498"))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("499 left for today", self.sent[0])

    def test_missing_or_odd_header(self):
        for value in (None, "", "abc", "-1", "12.5", "\u00b2", 12, mock.MagicMock()):
            self.assertIsNone(self.note(Reply(value)), repr(value))
        for reply in (None, object(), mock.MagicMock()):
            self.assertIsNone(self.note(reply))
        self.assertEqual(self.sent, [])

    def test_429_for_going_too_fast_is_not_low(self):
        burst = {"x-ratelimit-burst-remaining": "0", "retry-after": "2"}
        self.note(Reply("8000", status=429, **burst))
        self.note(Reply(None, status=429, **burst))
        self.assertEqual(self.sent, [])

    def test_429_with_the_day_used_up_sends(self):
        self.note(Reply("0", status=429))
        self.assertIn("0 left for today", self.sent[0])


class OncePerDay(Base):
    def alert(self, when, **kw):
        return pt_alert.alert(499, now=when, state_dir=self.dir, **kw)

    def test_next_utc_day_sends_again(self):
        self.assertTrue(self.alert(DAY))
        self.assertFalse(self.alert(DAY.replace(hour=23, minute=59)))
        self.assertTrue(self.alert(DAY.replace(day=30, hour=0, minute=0)))
        self.assertEqual(len(self.sent), 2)

    def test_mark_survives_a_restart(self):
        self.alert(DAY)
        with open(os.path.join(self.dir, "pt_low_alert.json")) as f:
            self.assertEqual(json.load(f)["day"], "2026-12-29")

    def test_two_processes_at_once_send_one(self):
        ctx = multiprocessing.get_context("fork")
        out = os.path.join(self.dir, "out")
        for round_ in range(20):
            state_dir, barrier = os.path.join(self.dir, str(round_)), ctx.Barrier(2)
            procs = [ctx.Process(target=race, args=(state_dir, out, barrier)) for _ in range(2)]
            for p in procs:
                p.start()
            for p in procs:
                p.join(10)
                self.assertEqual(p.exitcode, 0)
        with open(out) as f:
            self.assertEqual(len(f.readlines()), 20)

    def test_failed_send_waits_then_tries_again(self):
        calls = []

        def broken(text):
            calls.append(text)
            raise OSError("secret-token-in-here")
        with self.assertLogs("pt_alert", "WARNING") as logs:
            self.assertFalse(self.alert(DAY, sender=broken))
        self.assertNotIn("secret-token", "".join(logs.output))
        self.assertFalse(self.alert(DAY.replace(minute=14), sender=broken))     # not on every request
        self.assertEqual(len(calls), 1)
        self.assertTrue(self.alert(DAY.replace(minute=15)))
        self.assertFalse(self.alert(DAY.replace(minute=45)))
        self.assertEqual(len(self.sent), 1)

    def test_a_mark_that_cannot_be_saved_sends_nothing_and_does_not_raise(self):
        blocked = os.path.join(self.dir, "a-file")
        open(blocked, "w").close()
        with self.assertLogs("pt_alert", "WARNING"):
            self.assertFalse(pt_alert.alert(499, now=DAY, state_dir=blocked))
        self.assertEqual(self.sent, [])

    def test_slow_discord_does_not_delay_a_request(self):
        release = threading.Event()
        with mock.patch.object(pt_alert, "send_dm", lambda text: release.wait(5)):
            start = time.monotonic()
            thread = pt_alert.note(Reply("10"))
            took = time.monotonic() - start
            self.assertLess(took, 0.5)
            self.assertTrue(thread.is_alive())
            self.assertIsNone(pt_alert.note(Reply("9")))          # the next request starts nothing
            release.set()
            thread.join(5)


class Words(unittest.TestCase):
    def test_reset_time_in_eastern(self):
        winter = pt_alert.message(1, datetime(2026, 12, 29, 15, tzinfo=timezone.utc))
        summer = pt_alert.message(1, datetime(2027, 7, 1, 15, tzinfo=timezone.utc))
        self.assertIn("resets at 7 PM Eastern", winter)
        self.assertIn("resets at 8 PM Eastern", summer)
        # the night the clocks go forward (2027-03-14 07:00 UTC): the NEXT reset is already on summer time
        self.assertIn("8 PM", pt_alert.message(1, datetime(2027, 3, 14, 1, tzinfo=timezone.utc)))
        self.assertIn("searches and new prices may stop until then", winter.lower())


class FakeDiscord(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.seen.append((self.path, body))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"id": "77"}')

    def log_message(self, *args):
        pass


class RealSender(unittest.TestCase):
    """send_dm really goes through scripts/discord-approve.py, to a fake Discord."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.env = os.path.join(self.dir, "env")
        with open(self.env, "w") as f:
            f.write("DISCORD_BOT_TOKEN=fake-token\nOWNER_DISCORD_ID=42\n")
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeDiscord)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        FakeDiscord.seen.clear()
        self.state = os.path.join(self.dir, "approvals")
        p = mock.patch.dict(os.environ, {"BUYNDER_ENV_FILE": self.env, "APPROVAL_STATE_DIR": self.state,
                                         "DISCORD_API_BASE": f"http://127.0.0.1:{server.server_port}"})
        p.start()
        self.addCleanup(p.stop)

    def test_sends_a_dm_and_leaves_approvals_alone(self):
        pt_alert.send_dm("hello")
        self.assertEqual([path for path, _ in FakeDiscord.seen], ["/users/@me/channels", "/channels/77/messages"])
        self.assertEqual(FakeDiscord.seen[0][1], {"recipient_id": "42"})
        self.assertEqual(FakeDiscord.seen[1][1]["content"], "hello")
        self.assertFalse(os.path.exists(self.state))

    def test_bot_not_set_up_raises(self):
        open(self.env, "w").close()
        with self.assertRaises(RuntimeError):
            pt_alert.send_dm("hello")
        self.assertEqual(FakeDiscord.seen, [])


class EveryCaller(unittest.TestCase):
    def test_every_file_that_calls_poketrace_reports_the_count(self):
        missing = []
        for folder in ("", "scripts", "agents", "alerts"):
            for name in sorted(os.listdir(os.path.join(ROOT, folder))):
                if not name.endswith(".py"):
                    continue
                with open(os.path.join(ROOT, folder, name), encoding="utf-8") as f:
                    text = f.read()
                if "api.poketrace.com" in text and "pt_alert.note(" not in text:
                    missing.append(os.path.join(folder, name))
        self.assertEqual(missing, [])

    def test_the_main_callers_pass_their_reply_on(self):
        from tests.appload import load_app
        app = load_app()
        os.environ.setdefault("POKETRACE_API_KEY", "test-key")
        import sync_market
        import update_prices
        sys.path.insert(0, os.path.join(ROOT, "agents"))
        import price_doctor
        reply = mock.MagicMock(status_code=200)
        reply.headers = {"x-ratelimit-remaining": "499"}
        reply.json.return_value = {"data": {}}
        with mock.patch.object(pt_alert, "note") as note, mock.patch("requests.get", return_value=reply), \
             mock.patch("time.sleep"):
            app.PT_CACHE.clear()
            app.poketrace_get("/cards/x")
            sync_market.fetch_page({}, {})
            update_prices.call("/cards/x")
            price_doctor.PokeTrace("k", sleep=lambda s: None, get=lambda *a, **k: reply).card("x")
        self.assertEqual(note.call_args_list, [mock.call(reply)] * 4)


if __name__ == "__main__":
    unittest.main()
