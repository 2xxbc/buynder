"""pt_alert: DM the owner when PokeTrace requests run low for the day.

Every place that calls PokeTrace hands its reply to note(). Below LOW requests left, one Discord DM is sent for that
PokeTrace day (it resets at 00:00 UTC), however many gunicorn workers, cron jobs or restarts see it.
It makes no PokeTrace requests, never raises, and sends in the background so no page or job waits for Discord.

The day's mark is data/pt_low_alert.json, changed only while holding a file lock, so it is safe between processes.

    BUYNDER_ENV_FILE=~/pokemarket/.env venv/bin/python pt_alert.py --test     # send one test DM (uses no mark)
"""
import fcntl
import importlib.util
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

LOW = 500                 # alert when FEWER than this many requests are left
RETRY_SECONDS = 900       # after a failed send, wait this long before trying again
LOOK_SECONDS = 60         # one process looks at the mark at most this often

ROOT = os.path.dirname(os.path.abspath(__file__))
STATE_DIR = os.path.join(ROOT, "data")
log = logging.getLogger("pt_alert")

_next_look = 0.0
_mutex = threading.Lock()


def note(response):
    """Look at one PokeTrace reply. Returns the background thread if one was started (tests), else None."""
    global _next_look
    try:
        # The daily count. PokeTrace's short "too fast" limit has its own Burst headers, which are ignored here.
        raw = response.headers.get("x-ratelimit-remaining")
        if not isinstance(raw, str) or not raw.isdigit() or int(raw) >= LOW:
            return None
        with _mutex:
            now = time.monotonic()
            if now < _next_look:
                return None
            _next_look = now + LOOK_SECONDS
        # Not a daemon thread: a script that is about to end still finishes sending.
        thread = threading.Thread(target=alert, args=(int(raw),), name="pt-low-alert")
        thread.start()
        return thread
    except Exception as e:                      # an alert problem must never break a page or a job
        log.warning("pt_alert: could not check a reply (%s)", type(e).__name__)
        return None


def message(remaining, now):
    """The DM. `now` is an aware datetime; the reset is the next 00:00 UTC, shown in Eastern time."""
    reset = (now.astimezone(timezone.utc) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    eastern = reset.astimezone(ZoneInfo("America/New_York"))
    return (f"PokeTrace requests are running low: {remaining:,} left for today. "
            f"The limit resets at {eastern.hour % 12 or 12} {'PM' if eastern.hour >= 12 else 'AM'} Eastern. "
            "Searches and new prices may stop until then.")


def send_dm(text):
    """The owner DM, through the code behind `discord-approve.py --notify`. Raises if it was not sent.
    Only its send functions are used: the approvals file and the hook are never touched."""
    spec = importlib.util.spec_from_file_location("discord_approve", os.path.join(ROOT, "scripts", "discord-approve.py"))
    bot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bot)
    token, owner = bot.bot_keys()
    if not (token and owner):
        raise RuntimeError("the Discord bot is not set up")
    bot.send(token, bot.open_dm(token, owner), text)


def _change_mark(state_dir, change):
    """Read the mark, let change(mark) return a new one (or None for no change), save it. One process at a time."""
    os.makedirs(state_dir, exist_ok=True)
    path = os.path.join(state_dir, "pt_low_alert.json")
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)         # released when the file closes, even if the process dies
        try:
            with open(path, encoding="utf-8") as f:
                mark = json.load(f)
            if not isinstance(mark, dict):
                mark = {}
        except (OSError, ValueError):
            mark = {}
        new = change(mark)
        if new is not None:
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(new, f)
            os.replace(path + ".tmp", path)
        return new


def alert(remaining, now=None, sender=None, state_dir=None):
    """Send today's message unless it was already taken. True only if this call sent it."""
    try:
        now = now or datetime.now(timezone.utc)
        state_dir = state_dir or STATE_DIR
        day, stamp = now.astimezone(timezone.utc).date().isoformat(), now.timestamp()

        def claim(mark):
            if mark.get("day") == day and (mark.get("state") != "failed" or stamp - mark.get("at", 0) < RETRY_SECONDS):
                return None                      # sent, being sent, or failed only a moment ago
            return {"day": day, "state": "taken", "at": stamp}

        if not _change_mark(state_dir, claim):
            return False
        try:
            (sender or send_dm)(message(remaining, now))
        except Exception as e:
            log.warning("pt_alert: the Discord message was not sent (%s)", type(e).__name__)   # type only: never a token
            _change_mark(state_dir, lambda mark: {"day": day, "state": "failed", "at": stamp})
            return False
        return True
    except Exception as e:
        log.warning("pt_alert: %s", type(e).__name__)
        return False


if __name__ == "__main__":
    if sys.argv[1:] != ["--test"]:
        sys.exit("usage: pt_alert.py --test")
    try:
        send_dm("Test only, nothing is wrong. " + message(LOW - 1, datetime.now(timezone.utc)))
    except Exception as e:
        sys.exit(f"Not sent ({type(e).__name__}): {e}")
    print("Test message sent.")
