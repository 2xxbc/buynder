"""My grade checks (migration 016). A Flask Blueprint; app.py switches it on with one line:

    import grade_tracker
    grade_tracker.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error)

The person CHOOSES to save a grade check, as numbers only (our grade, range, confidence, the four sub-scores, the card's name, the day, our grading code version).
Later they enter the real grade that came back and the company. Each person sees only their own; they can edit or delete entries.
NEVER a photo, a close-up or any picture data: the routes read a fixed list of number fields and ignore everything else.

  GET    /grade-log          {"available": bool, "entries": [...], "summary": {company: {...}}}
  POST   /grade-log          {card_name, set_name?, local_day?, result: {grade, range, confidence, subscores: {centering|corners|edges|surface: {score}}}}
  PUT    /grade-log/<id>     {real_company, real_grade} (both, or both null to clear) and/or {card_name, set_name}
  DELETE /grade-log/<id>

Summary (only entries with a real grade, one block per company, companies never mixed): cards, exact (same number as ours), within one, and "too_few" under 10 cards.
Without the table every route says "not available yet" and GET answers {"available": false}; nothing else in the app changes.
"""
import math
import re
from datetime import date, datetime, timedelta, timezone

import mysql.connector
from flask import Blueprint, request
from flask_login import current_user, login_required

import grade_combine

bp = Blueprint("grade_tracker", __name__)
ctx = {}
LIMITS = {}
COMPANIES = ("PSA", "BGS", "CGC", "TAG", "ACE", "SGC", "OTHER")
MIN_FOR_SUMMARY = 10
MAX_ENTRIES = 500
MAX_BYTES = 4000
SUBS = ("centering", "corners", "edges", "surface")
NOT_FOUND = ({"error": "Entry not found."}, 404)


def limited(rule):
    def wrap(fn):
        LIMITS[fn.__name__] = rule
        return fn
    return wrap


def init_app(app, *, db_config, limiter, server_error):
    ctx.update(db_config=db_config, limiter=limiter, server_error=server_error)
    app.register_blueprint(bp)
    for name, rule in LIMITS.items():
        key = f"grade_tracker.{name}"
        app.view_functions[key] = limiter.limit(rule)(app.view_functions[key])


def connect():
    return mysql.connector.connect(**ctx["db_config"])


def has_table(cursor):
    cursor.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = 'grade_checks'")
    return cursor.fetchone()["n"] > 0


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def small_int(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v != int(v) or not lo <= v <= hi:
        raise ValueError("number")
    return int(v)


def clean_text(v, required=False):
    if v is None or (isinstance(v, str) and not v.strip()):
        if required:
            raise ValueError("text")
        return None
    if not isinstance(v, str):
        raise ValueError("text")
    t = re.sub(r"\s+", " ", v).strip()
    if len(t) > 120 or any(ord(ch) < 32 for ch in t):
        raise ValueError("text")
    return t


def clean_day(v, fallback):
    """The person's own calendar day as YYYY-MM-DD, only when it is within one day of the server's UTC day (anything else: the server's day)."""
    try:
        d = date.fromisoformat(v) if isinstance(v, str) else None
    except ValueError:
        d = None
    return d if d and abs((d - fallback).days) <= 1 else fallback


def clean_real(company, grade):
    """-> (company, grade) both set, or (None, None) both empty. Grades go in steps of 0.5 from 1 to 10."""
    if company in (None, "") and grade in (None, ""):
        return None, None
    if company not in COMPANIES:
        raise ValueError("company")
    try:
        g = float(grade)
    except (TypeError, ValueError):
        raise ValueError("grade")
    if isinstance(grade, bool) or not math.isfinite(g) or not 1 <= g <= 10 or (g * 2) != int(g * 2):
        raise ValueError("grade")
    return company, g


def clean_result(res):
    """The grade check result -> the numbers to save. Only these fields are read; a picture or anything else in it is ignored, never stored."""
    if not isinstance(res, dict):
        raise ValueError("result")
    rng = res.get("range")
    if not isinstance(rng, list) or len(rng) != 2:
        raise ValueError("range")
    out = {"our_grade": small_int(res.get("grade"), 1, 10), "range_low": small_int(rng[0], 1, 10), "range_high": small_int(rng[1], 1, 10)}
    if out["range_low"] > out["range_high"]:
        raise ValueError("range")
    if res.get("confidence") not in ("low", "medium", "high"):
        raise ValueError("confidence")
    out["confidence"] = res["confidence"]
    subs = res.get("subscores")
    if not isinstance(subs, dict):
        raise ValueError("subscores")
    for k in SUBS:
        sc = (subs.get(k) or {}).get("score") if isinstance(subs.get(k), dict) else None
        out[k] = None if sc is None else small_int(sc, 1, 10)
    return out


def shape(row):
    return {"id": row["id"], "card_name": row["card_name"], "set_name": row["set_name"], "checked_on": row["checked_on"].isoformat(),
            "our_grade": row["our_grade"], "range": [row["range_low"], row["range_high"]], "confidence": row["confidence"],
            "subscores": {k: row[k] for k in SUBS}, "code_version": row["code_version"],
            "real_company": row["real_company"], "real_grade": None if row["real_grade"] is None else float(row["real_grade"]),
            "real_on": row["real_on"].isoformat() if row["real_on"] else None}


def summarize(entries):
    """Per company with a real grade: cards, exact, within one. Under MIN_FOR_SUMMARY cards the counts are still shown but flagged too_few (no verdict)."""
    by = {}
    for e in entries:
        if e["real_company"] is None or e["real_grade"] is None:
            continue
        b = by.setdefault(e["real_company"], {"cards": 0, "exact": 0, "within_one": 0})
        b["cards"] += 1
        diff = abs(e["our_grade"] - e["real_grade"])
        b["exact"] += diff == 0
        b["within_one"] += diff <= 1
    for b in by.values():
        b["too_few"] = b["cards"] < MIN_FOR_SUMMARY
    return by


@bp.route("/grade-log", methods=["GET"])
@login_required
def list_log():
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not has_table(cur):
            return {"available": False, "entries": [], "summary": {}}
        cur.execute("SELECT * FROM grade_checks WHERE user_id = %s ORDER BY checked_on DESC, id DESC LIMIT %s", (current_user.id, MAX_ENTRIES))
        entries = [shape(r) for r in cur.fetchall()]
        return {"available": True, "entries": entries, "summary": summarize(entries), "min_for_summary": MIN_FOR_SUMMARY}
    finally:
        conn.close()


@bp.route("/grade-log", methods=["POST"])
@limited("30 per minute;300 per day")
@login_required
def save_check():
    if request.content_length and request.content_length > MAX_BYTES:
        return {"error": "That request is too big."}, 413
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return {"error": "Send the card and the grade check result."}, 400
    try:
        nums = clean_result(body.get("result"))
        name = clean_text(body.get("card_name"), required=True)
        set_name = clean_text(body.get("set_name"))
    except ValueError:
        return {"error": "Add the card's name (up to 120 characters) and save a result that was just worked out."}, 400
    today = utcnow().date()
    day = clean_day(body.get("local_day"), today)
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not has_table(cur):
            return {"error": "Saving grade checks is not available yet."}, 503
        cur.execute("SELECT COUNT(*) AS n FROM grade_checks WHERE user_id = %s", (current_user.id,))
        if cur.fetchone()["n"] >= MAX_ENTRIES:
            return {"error": f"You have {MAX_ENTRIES} saved checks. Delete some first."}, 400
        now = utcnow()
        cur.execute(
            "INSERT INTO grade_checks (user_id, card_name, set_name, checked_on, our_grade, range_low, range_high, confidence, centering, corners, edges, surface, "
            "code_version, created_at, updated_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (current_user.id, name, set_name, day, nums["our_grade"], nums["range_low"], nums["range_high"], nums["confidence"], nums["centering"], nums["corners"],
             nums["edges"], nums["surface"], grade_combine.GRADING_VERSION, now, now))
        conn.commit()
        return {"ok": True, "id": cur.lastrowid}, 201
    finally:
        conn.close()


@bp.route("/grade-log/<int:entry_id>", methods=["PUT"])
@limited("60 per minute;600 per day")
@login_required
def edit_entry(entry_id):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return {"error": "Nothing to change."}, 400
    sets, args = [], []
    try:
        if "real_company" in body or "real_grade" in body:
            company, grade = clean_real(body.get("real_company"), body.get("real_grade"))
            sets += ["real_company = %s", "real_grade = %s", "real_on = %s"]
            args += [company, grade, utcnow().date() if company else None]
        if "card_name" in body:
            sets.append("card_name = %s")
            args.append(clean_text(body["card_name"], required=True))
        if "set_name" in body:
            sets.append("set_name = %s")
            args.append(clean_text(body["set_name"]))
    except ValueError:
        return {"error": "Choose the company and a grade from 1 to 10 (halves are fine, like 9.5), or leave both empty. The card name needs 1 to 120 characters."}, 400
    if not sets:
        return {"error": "Nothing to change."}, 400
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not has_table(cur):
            return {"error": "Saving grade checks is not available yet."}, 503
        cur.execute("SELECT id FROM grade_checks WHERE id = %s AND user_id = %s", (entry_id, current_user.id))
        if not cur.fetchone():
            return NOT_FOUND
        cur.execute(f"UPDATE grade_checks SET {', '.join(sets)}, updated_at = %s WHERE id = %s AND user_id = %s", (*args, utcnow(), entry_id, current_user.id))
        conn.commit()
        cur.execute("SELECT * FROM grade_checks WHERE id = %s AND user_id = %s", (entry_id, current_user.id))
        return {"ok": True, "entry": shape(cur.fetchone())}
    finally:
        conn.close()


@bp.route("/grade-log/<int:entry_id>", methods=["DELETE"])
@limited("60 per minute;600 per day")
@login_required
def delete_entry(entry_id):
    conn = connect()
    try:
        cur = conn.cursor(dictionary=True)
        if not has_table(cur):
            return {"error": "Saving grade checks is not available yet."}, 503
        cur.execute("DELETE FROM grade_checks WHERE id = %s AND user_id = %s", (entry_id, current_user.id))
        conn.commit()
        return ({"ok": True}) if cur.rowcount else NOT_FOUND
    finally:
        conn.close()
