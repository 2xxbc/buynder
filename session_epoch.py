"""Session epoch: lets a password reset sign out every other device.

Each account has a counter, users.session_epoch (migration 012). The login cookie stores the counter's value from
when it was made; each request compares it with the database (the user loader already reads the users row, so this
adds no query). A password reset adds 1, so every older cookie stops working. A cookie with no number counts as 0,
which is every account's starting value: existing logins survive the migration. Before the migration the column
does not exist and nothing is checked.
"""
import time

import mysql.connector

_STATE = {"on": None, "checked": 0.0}      # does the column exist? "no" is re-checked every 10 minutes
RECHECK_SECONDS = 600


def column_expected(now=None):
    now = time.time() if now is None else now
    return _STATE["on"] is not False or now - _STATE["checked"] >= RECHECK_SECONDS


def _is_missing_column(err):
    return getattr(err, "errno", None) == 1054


def load_row(cursor, user_id, now=None):
    """The users row (id, username, email, session_epoch), or None. session_epoch is 0 before the migration."""
    now = time.time() if now is None else now
    if column_expected(now):
        try:
            cursor.execute("SELECT id, username, email, session_epoch FROM users WHERE id = %s", (user_id,))
            _STATE.update(on=True, checked=now)
            return cursor.fetchone()
        except mysql.connector.Error as err:
            if not _is_missing_column(err):
                raise
            _STATE.update(on=False, checked=now)
    cursor.execute("SELECT id, username, email FROM users WHERE id = %s", (user_id,))
    row = cursor.fetchone()
    if row is not None:
        row["session_epoch"] = 0
    return row


def cookie_is_current(cookie_epoch, db_epoch):
    """A cookie with no number counts as 0."""
    return _num(cookie_epoch) == _num(db_epoch)


def _num(value):
    """Whole numbers only; anything else (missing, odd) counts as 0."""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def bump(cursor, user_id):
    """Sign out everything made before now. Harmless before the migration (the column is not there yet)."""
    try:
        cursor.execute("UPDATE users SET session_epoch = session_epoch + 1 WHERE id = %s", (user_id,))
    except mysql.connector.Error as err:
        if not _is_missing_column(err):
            raise


def epoch_of(cursor, user_id):
    """Current value for a freshly logged-in user (0 if the column is not there yet)."""
    try:
        cursor.execute("SELECT session_epoch FROM users WHERE id = %s", (user_id,))
    except mysql.connector.Error as err:
        if _is_missing_column(err):
            return 0
        raise
    row = cursor.fetchone()
    if not row:
        return 0
    return int((row["session_epoch"] if isinstance(row, dict) else row[0]) or 0)
