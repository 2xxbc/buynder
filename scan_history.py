"""Scan history: one row per scan in scan_log, the owner's own photos on disk, an owner-only "Recent scans" view.

Everything here is best effort: if the table is missing (migration 010 not run yet) or the disk is full, the scan
itself still works and nothing is shown to the person. Hooked into the app with init_app(app, db_config, ...), so
the scan and add-to-collection routes themselves are untouched.
"""
import json
import json_input
import os
import re
import time

import mysql.connector
from timeutil import utc_iso
from flask import g, jsonify, request, send_file
from flask_login import current_user

KEEP_DAYS = 90
PHOTO_DIR = os.environ.get("SCAN_PHOTO_DIR") or os.path.expanduser("~/buynder-ml/scan-photos")
PHOTO_EXT = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


def owner_ids(cursor=None):
    """User ids whose photos are saved and who may open the Recent scans page. SCAN_OWNER_IDS="1,4" in .env;
    default: the first account (lowest id), which is the owner's."""
    raw = os.environ.get("SCAN_OWNER_IDS", "").strip()
    ids = {int(x) for x in re.findall(r"\d+", raw)}
    if ids or cursor is None:
        return ids
    cursor.execute("SELECT MIN(id) FROM users")
    row = cursor.fetchone()
    value = (row[0] if not isinstance(row, dict) else next(iter(row.values()))) if row else None
    return {int(value)} if value is not None else set()


def is_owner(cursor, user_id):
    return int(user_id) in owner_ids(cursor)


def summarize(data, took_ms):
    """The columns for scan_log from a /scan-card answer (never raises on odd data)."""
    matches = data.get("matches") or []
    slab = data.get("slab") or {}
    how = "slab" if slab else (data.get("how") if data.get("how") in ("image", "text") else "text")
    best = data.get("best_match")
    unsure = data.get("unsure")
    confident = 1 if (best or (unsure is False) or (unsure is None and data.get("confident", False))) else 0
    top = [[m.get("poketrace_id"), m.get("match_score")] for m in matches[:5] if isinstance(m, dict)]
    return {"how": how, "read_text": (data.get("detected_name") or None) and str(data["detected_name"])[:200],
            "slab_company": slab.get("company"), "slab_grade": slab.get("grade"),
            "slab_cert": slab.get("cert") and str(slab["cert"])[:20],
            "top_matches": json.dumps(top), "best_match": best, "confident": confident, "took_ms": int(took_ms)}


def log_scan(conn, user_id, data, took_ms, photo=None):
    """Insert the row; save the photo when this user is an owner. -> scan id, or None when logging is off."""
    cur = conn.cursor()
    row = summarize(data, took_ms)
    keep_photo = bool(photo) and is_owner(cur, user_id)
    cur.execute(
        "INSERT INTO scan_log (user_id, how, read_text, slab_company, slab_grade, slab_cert, top_matches, best_match, confident, took_ms, has_photo)"
        " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (user_id, row["how"], row["read_text"], row["slab_company"], row["slab_grade"], row["slab_cert"],
         row["top_matches"], row["best_match"], row["confident"], row["took_ms"], 1 if keep_photo else 0))
    scan_id = cur.lastrowid
    conn.commit()
    cur.close()
    if keep_photo and isinstance(scan_id, int):                      # no real row id, no file (never name a file after junk)
        try:
            os.makedirs(PHOTO_DIR, mode=0o700, exist_ok=True)
            with open(os.path.join(PHOTO_DIR, f"{scan_id}.{photo[1]}"), "wb") as f:
                f.write(photo[0])
        except OSError:
            c2 = conn.cursor()
            c2.execute("UPDATE scan_log SET has_photo = 0 WHERE id = %s", (scan_id,))
            conn.commit()
            c2.close()
    return scan_id


def mark_picked(conn, user_id, scan_id, poketrace_id, action):
    """The person added or watched poketrace_id from this scan. Only their own scan; the first pick is kept."""
    cur = conn.cursor()
    cur.execute("UPDATE scan_log SET picked_id = %s, picked_action = %s, picked_at = NOW() "
                "WHERE id = %s AND user_id = %s AND picked_id IS NULL", (poketrace_id, action, int(scan_id), user_id))
    conn.commit()
    cur.close()


def photo_path(scan_id):
    for ext in PHOTO_EXT.values():
        p = os.path.join(PHOTO_DIR, f"{int(scan_id)}.{ext}")
        if os.path.exists(p):
            return p
    return None


def cleanup(conn, days=KEEP_DAYS, now=None):
    """Delete rows and photos older than `days`. -> (rows deleted, photos deleted)."""
    cur = conn.cursor()
    cur.execute("SELECT id FROM scan_log WHERE created_at < NOW() - INTERVAL %s DAY", (int(days),))
    ids = [r[0] if not isinstance(r, dict) else r["id"] for r in cur.fetchall()]
    photos = 0
    for sid in ids:
        p = photo_path(sid)
        if p:
            try:
                os.remove(p)
                photos += 1
            except OSError:
                pass
    cur.execute("DELETE FROM scan_log WHERE created_at < NOW() - INTERVAL %s DAY", (int(days),))
    conn.commit()
    cur.close()
    # photos whose row is already gone (a missed run, or a failed delete)
    cutoff = (now or time.time()) - days * 86400
    if os.path.isdir(PHOTO_DIR):
        for name in os.listdir(PHOTO_DIR):
            f = os.path.join(PHOTO_DIR, name)
            try:
                if re.fullmatch(r"\d+\.(jpg|png|webp)", name) and os.path.isfile(f) and os.path.getmtime(f) < cutoff:
                    os.remove(f)
                    photos += 1
            except OSError:
                pass
    return len(ids), photos


def recent(conn, limit=100, misses_only=False):
    """Newest scans first. A 'miss' = the person picked a card other than the one we ranked first, or picked nothing
    and we were not sure."""
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT s.*, u.username FROM scan_log s JOIN users u ON u.id = s.user_id ORDER BY s.id DESC LIMIT %s",
                (min(int(limit), 500) * (4 if misses_only else 1),))
    rows = cur.fetchall()
    cur.close()
    out = []
    for r in rows:
        try:
            top = json.loads(r.get("top_matches") or "[]")
        except ValueError:
            top = []
        first = top[0][0] if top else None
        picked = r.get("picked_id")
        miss = bool((picked and picked != first) or (not picked and not r.get("confident")))
        out.append({"id": r["id"], "at": utc_iso(r.get("created_at")),
                    "user": r.get("username"), "how": r["how"], "read_text": r.get("read_text"),
                    "slab": {"company": r.get("slab_company"), "grade": r.get("slab_grade"), "cert": r.get("slab_cert")} if r.get("slab_company") or r.get("slab_cert") else None,
                    "top": top, "best_match": r.get("best_match"), "confident": bool(r.get("confident")),
                    "took_ms": r.get("took_ms"), "has_photo": bool(r.get("has_photo")),
                    "picked_id": picked, "picked_action": r.get("picked_action"), "miss": miss})
    if misses_only:
        out = [o for o in out if o["miss"]][:limit]
    return out


def names_for(conn, ids):
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    cur = conn.cursor()
    cur.execute("SELECT poketrace_id, name, set_name, card_number FROM market_cards WHERE poketrace_id IN (%s)" % ",".join(["%s"] * len(ids)), ids)
    out = {r[0]: {"name": r[1], "set": r[2], "number": r[3]} for r in cur.fetchall()}
    cur.close()
    return out


def init_app(app, db_config):
    """Wire it in: after_request hooks on the existing routes, plus the owner-only routes."""
    def connect():
        return mysql.connector.connect(**db_config)

    @app.before_request
    def _scan_start():
        if request.path == "/scan-card" and request.method == "POST":
            g.scan_t0 = time.time()
            g.scan_photo = None
            f = request.files.get("image")
            if f is not None:
                try:
                    raw = f.read()
                    f.stream.seek(0)
                    import safe_image
                    fmt = safe_image.photo_format(raw)       # accepted formats only; the pictures are read in header only
                    if fmt in PHOTO_EXT:
                        g.scan_photo = (raw, PHOTO_EXT[fmt])
                except Exception:
                    g.scan_photo = None

    @app.after_request
    def _scan_after(resp):
        try:
            if not current_user.is_authenticated:
                return resp
            if request.path == "/scan-card" and request.method == "POST" and resp.status_code == 200 and resp.is_json:
                data = resp.get_json()
                if isinstance(data, dict) and not data.get("blurry") and ("matches" in data or data.get("how")):
                    conn = connect()
                    try:
                        sid = log_scan(conn, current_user.id, data, (time.time() - g.get("scan_t0", time.time())) * 1000, g.get("scan_photo"))
                        data["scan_id"] = sid
                        cur = conn.cursor()
                        data["scan_owner"] = is_owner(cur, current_user.id)
                        cur.close()
                    finally:
                        conn.close()
                    resp.set_data(json.dumps(data))
            elif request.method == "POST" and request.path.startswith("/add-to-collection/") and resp.status_code == 200:
                body = json_input.body()
                if body.get("scan_id"):
                    conn = connect()
                    try:
                        cur = conn.cursor()
                        cur.execute("SELECT poketrace_id FROM products WHERE id = %s AND user_id = %s", (int(request.path.rsplit("/", 1)[1]), current_user.id))
                        row = cur.fetchone()
                        cur.close()
                        if row:
                            mark_picked(conn, current_user.id, body["scan_id"], row[0], "collection")
                    finally:
                        conn.close()
            elif request.path.startswith("/save-card-poketrace/") and resp.status_code == 200 and request.args.get("scan"):
                if (resp.get_json(silent=True) or {}).get("success"):
                    conn = connect()
                    try:
                        mark_picked(conn, current_user.id, request.args["scan"], request.path.split("/", 2)[2], "watchlist")
                    finally:
                        conn.close()
        except Exception as exc:
            app.logger.warning("scan_history hook skipped: %s", exc, exc_info=False)     # never let history break a scan or an add
        return resp

    def owner_only():
        conn = connect()
        try:
            cur = conn.cursor()
            ok = current_user.is_authenticated and is_owner(cur, current_user.id)
            cur.close()
        finally:
            conn.close()
        return ok

    @app.route("/admin/scans")
    def admin_scans():
        if not owner_only():
            return {"error": "Not found"}, 404
        conn = connect()
        try:
            rows = recent(conn, limit=int(request.args.get("limit", 100)), misses_only=request.args.get("misses") == "1")
            names = names_for(conn, [m[0] for r in rows for m in r["top"]] + [r["picked_id"] for r in rows])
        finally:
            conn.close()
        for r in rows:
            r["top"] = [{"id": m[0], "score": m[1], **(names.get(m[0]) or {})} for m in r["top"]]
            r["picked"] = names.get(r["picked_id"]) if r["picked_id"] else None
        return jsonify({"scans": rows, "keep_days": KEEP_DAYS})

    @app.route("/admin/scans/<int:scan_id>/photo")
    def admin_scan_photo(scan_id):
        if not owner_only():
            return {"error": "Not found"}, 404
        p = photo_path(scan_id)
        if not p:
            return {"error": "Not found"}, 404
        return send_file(p, max_age=0)
