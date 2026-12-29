"""Rate-limit counters that every gunicorn worker shares (migration 020), for the limits that protect accounts.

Flask-Limiter's own "memory://" storage is per worker: with 3 workers every limit is really up to 3 times higher, and a restart resets it.
This storage keeps the counters in MySQL instead, in the table rate_counters:
  - key_hash is HMAC-SHA256(site secret, the limiter's key), so no address, email or username is ever stored;
  - each row is one fixed window (hits + the time it ends); a new window starts when the old one has ended;
  - rows are deleted an hour after their window ended (a small clean-up now and then).
Before migration 020 (no table), or if MySQL fails for a moment, it silently counts in memory exactly like today: it never blocks anyone
because of its own trouble, and never lets the table's absence break login.

Use: Limiter(..., storage_uri="buynder-shared://") after shared_limits.configure(db_config, secret).
"""
import hashlib
import hmac
import random
import time

import mysql.connector
from limits.storage import MemoryStorage, Storage

_CFG = {"db": None, "secret": b""}
_STATE = {"on": None, "checked": 0.0}
RECHECK_SECONDS = 30


def configure(db_config, secret):
    _CFG["db"] = db_config
    _CFG["secret"] = (secret or "buynder").encode() if isinstance(secret, str) or secret is None else bytes(secret)
    _STATE.update(on=None, checked=0.0)


def key_hash(key):
    return hmac.new(_CFG["secret"], str(key).encode(), hashlib.sha256).hexdigest()


class SharedStorage(Storage):
    STORAGE_SCHEME = ["buynder-shared"]
    base_exceptions = (mysql.connector.Error,)

    def __init__(self, uri=None, wrap_exceptions=False, **options):
        super().__init__(uri, wrap_exceptions=wrap_exceptions)
        self.memory = MemoryStorage()

    # -- is the table there?
    def _conn(self):
        """A connection, or None when the table is missing / MySQL is not reachable (then memory is used)."""
        now = time.time()
        if _CFG["db"] is None or (_STATE["on"] is False and now - _STATE["checked"] < RECHECK_SECONDS):
            return None
        try:
            conn = mysql.connector.connect(**_CFG["db"])
        except mysql.connector.Error:
            _STATE.update(on=False, checked=now)
            return None
        if _STATE["on"] is not True:
            try:
                cur = conn.cursor()
                cur.execute("SHOW TABLES LIKE 'rate_counters'")
                found = cur.fetchone() is not None
                cur.close()
            except mysql.connector.Error:
                found = False
            _STATE.update(on=found, checked=now)
            if not found:
                conn.close()
                return None
        return conn

    def _down(self):
        _STATE.update(on=False, checked=time.time())

    # -- the Storage interface
    def incr(self, key, expiry, amount=1):
        conn = self._conn()
        if conn is None:
            return self.memory.incr(key, expiry, amount)
        try:
            now = int(time.time())
            h = key_hash(key)
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO rate_counters (key_hash, hits, expires_at) VALUES (%s, %s, %s) "
                "ON DUPLICATE KEY UPDATE hits = IF(expires_at <= %s, %s, hits + %s), expires_at = IF(expires_at <= %s, %s, expires_at)",
                (h, amount, now + int(expiry), now, amount, amount, now, now + int(expiry)))
            cur.execute("SELECT hits FROM rate_counters WHERE key_hash = %s", (h,))
            row = cur.fetchone()
            if row is None:
                raise mysql.connector.Error("counter row missing")
            hits = int(row[0])
            if random.random() < 0.02:
                cur.execute("DELETE FROM rate_counters WHERE expires_at < %s LIMIT 1000", (now - 3600,))
            conn.commit()
            cur.close()
            return hits
        except mysql.connector.Error:
            self._down()
            return self.memory.incr(key, expiry, amount)
        finally:
            conn.close()

    def _row(self, key):
        conn = self._conn()
        if conn is None:
            return "memory"
        try:
            cur = conn.cursor()
            cur.execute("SELECT hits, expires_at FROM rate_counters WHERE key_hash = %s", (key_hash(key),))
            row = cur.fetchone()
            cur.close()
            return row
        except mysql.connector.Error:
            self._down()
            return "memory"
        finally:
            conn.close()

    def get(self, key):
        row = self._row(key)
        if row == "memory":
            return self.memory.get(key)
        return int(row[0]) if row and int(row[1]) > time.time() else 0

    def get_expiry(self, key):
        row = self._row(key)
        if row == "memory":
            return self.memory.get_expiry(key)
        return float(row[1]) if row else time.time()

    def check(self):
        return True

    def clear(self, key):
        self.memory.clear(key)
        conn = self._conn()
        if conn is None:
            return
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM rate_counters WHERE key_hash = %s", (key_hash(key),))
            conn.commit()
            cur.close()
        except mysql.connector.Error:
            self._down()
        finally:
            conn.close()

    def reset(self):
        self.memory.reset()
        conn = self._conn()
        if conn is None:
            return None
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM rate_counters")
            conn.commit()
            n = cur.rowcount
            cur.close()
            return n
        except mysql.connector.Error:
            self._down()
            return None
        finally:
            conn.close()
