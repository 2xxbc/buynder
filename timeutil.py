"""Times for the browser. The database stores UTC without a zone; say so with a "Z", or a browser reads the text as the visitor's LOCAL time
(an offer sent at 11:45 PM Eastern on Dec 27 showed Dec 28). Plain calendar dates (trade date, release date) are NOT moments and never go through here."""
from datetime import datetime, timezone


def utc_iso(dt):
    """datetime (UTC, with or without tzinfo) -> '2026-12-28T04:45:00Z'; None stays None."""
    if not dt:
        return None
    if isinstance(dt, datetime) and dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    text = dt.isoformat()
    return text if text.endswith("Z") else text + "Z"


def accepted_day(sent, now_utc):
    """The calendar day the person who accepted says it is for them ("YYYY-MM-DD" from their browser) -> a date.
    Taken only when it is a real date within ONE day of the UTC day (the whole span of real time zones); anything else (missing, nonsense, far off) gives the UTC day."""
    from datetime import date, timedelta
    utc_day = now_utc.date()
    if not isinstance(sent, str) or len(sent) != 10:
        return utc_day
    try:
        day = date.fromisoformat(sent)
    except ValueError:
        return utc_day
    return day if abs((day - utc_day).days) <= 1 else utc_day


_HAS = set()


def has_column(cur, table, column):
    """True when the table has the column (a later database change may add it). Only a YES is remembered, so running the change needs no restart."""
    key = (table, column)
    if key in _HAS:
        return True
    cur.execute("SELECT COUNT(*) AS n FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s AND COLUMN_NAME = %s", (table, column))
    row = cur.fetchone()
    n = row["n"] if isinstance(row, dict) else row[0]
    if n:
        _HAS.add(key)
    return bool(n)
