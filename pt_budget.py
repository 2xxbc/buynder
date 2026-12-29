"""How many PokeTrace requests are left today, shared by every gunicorn worker (a small file), and who may still spend them.

Every reply from PokeTrace says how many requests are left for the day; pt_alert.note() hands each reply to record(), which keeps the
newest number in data/pt_remaining.json together with the UTC day (PokeTrace resets at 00:00 UTC; a number from an earlier day is ignored).

blocked(logged_in) is True when a live PokeTrace call should NOT be made now:
  - logged-out visitors stop first, when fewer than VISITOR_RESERVE requests are left;
  - people with an account keep going until fewer than MEMBER_RESERVE are left (that last part is for saving cards and the owner's jobs).
Answers that come from our own caches never spend a request and are never blocked. It makes no PokeTrace requests, and a problem
reading or writing the file never stops a page (then nothing is blocked).
"""
import json
import os
import time
from datetime import datetime, timezone

STATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
VISITOR_RESERVE = 2000
MEMBER_RESERVE = 500
_LOOK = {"at": 0.0, "left": None}
LOOK_SECONDS = 5


def _path():
    return os.path.join(STATE_DIR, "pt_remaining.json")


def _today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def record(response):
    """Remember the 'requests left today' number of one PokeTrace reply. Never raises."""
    try:
        raw = response.headers.get("x-ratelimit-remaining")
        if not isinstance(raw, str) or not raw.isdigit():
            return
        os.makedirs(STATE_DIR, exist_ok=True)
        tmp = f"{_path()}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump({"day": _today(), "left": int(raw)}, f)
        os.replace(tmp, _path())
        _LOOK.update(at=time.monotonic(), left=int(raw))
    except Exception:
        pass


def left():
    """Requests left today (from the newest reply any worker saw), or None when unknown."""
    now = time.monotonic()
    if now - _LOOK["at"] < LOOK_SECONDS:
        return _LOOK["left"]
    value = None
    try:
        with open(_path()) as f:
            data = json.load(f)
        if data.get("day") == _today():
            value = int(data["left"])
    except Exception:
        value = None
    _LOOK.update(at=now, left=value)
    return value


def blocked(logged_in):
    n = left()
    if n is None:
        return False
    return n < (MEMBER_RESERVE if logged_in else VISITOR_RESERVE)
