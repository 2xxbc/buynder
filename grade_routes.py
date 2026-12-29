"""Grade check routes (login needed). A Flask Blueprint; app.py needs one line:

    import grade_routes
    grade_routes.init_app(app, limiter=limiter)

  POST /grade-photo   form: image, side=front|back   -> the photo gate for ONE photo (so a bad photo is retaken at once)
  POST /grade-check   form: front, back              -> both photos: gate, then the estimated grade (grade_combine.py)
  POST /grade-adjust  json: measurements + centering lines (+ answers: the person's own look at scratches and dents) -> the grade again (nothing stored)

The measuring happens in the local ML service (ml/grading.py, POST /grade-photo). Without it every route answers 503.
Nothing is saved: no photo is stored and there is no table. The result is an estimate, never an official grade."""
import io
import json
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from flask import Blueprint, g, request
from flask_login import current_user, login_required
from PIL import Image, ImageOps

import safe_image

import grade_combine

bp = Blueprint("grade", __name__)
ML_URL = os.environ.get("BUYNDER_ML_URL", "http://127.0.0.1:5055")      # "off" disables it
ML_TIMEOUT = (1.0, 25.0)
FORMATS = ("JPEG", "PNG", "MPO", "WEBP")
MAX_PIXELS = 50_000_000
LOG_FILE = os.environ.get("GRADE_LOG") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "grade.log")   # *.log is git-ignored
LOG_PATHS = ("/grade-photo", "/grade-check", "/grade-adjust")
_log_lock = threading.Lock()
LIMITS = {"photo": "30 per minute;300 per day", "check": "10 per minute;100 per day", "adjust": "60 per minute;600 per day"}


def ml_grade_photo(image_bytes, side, level=False, hint=None, lenient=False):
    """-> the service's JSON, or None when it is off, down or too slow. level = flatten tilted photos; hint = the camera's outline (see read_hint)."""
    if not ML_URL or ML_URL == "off":
        return None
    try:
        import requests
        params = {"side": side}
        if level:
            params["level"] = "1"
        if hint:
            params["hint"] = json.dumps(hint, separators=(",", ":"))
        if lenient:
            params["lenient"] = "1"
        r = requests.post(f"{ML_URL}/grade-photo", params=params, data=image_bytes, timeout=ML_TIMEOUT)
        return r.json() if r.status_code == 200 else None
    except Exception:
        return None


# ---- one line per request in grade.log (no photo, no names: time, route, user id, bytes, status, ML time) ----
@bp.before_app_request
def _start_timer():
    if request.path in LOG_PATHS:
        g.grade_t0 = time.monotonic()


@bp.after_app_request
def _log_request(resp):
    try:
        if request.path in LOG_PATHS:
            ms = int((time.monotonic() - getattr(g, "grade_t0", time.monotonic())) * 1000)
            uid = current_user.get_id() if current_user and current_user.is_authenticated else "-"
            ctype = (resp.mimetype or "-")
            line = "%s %s user=%s in=%sB status=%s out=%s total=%dms ml=%sms\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"), request.path, uid, request.content_length if request.content_length is not None else "?",
                resp.status_code, ctype, ms, getattr(g, "grade_ml_ms", "-"))
            with _log_lock, open(LOG_FILE, "a", encoding="utf-8") as f:
                f.write(line)
    except Exception:
        pass                                    # a logging problem must never break the grade check
    return resp


def read_photo(field):
    """-> (jpeg bytes, None) or (None, error text). Checks type and size before decoding pixels, then re-saves as JPEG (no metadata, no huge files)."""
    f = request.files.get(field)
    if f is None:
        return None, f"Missing the {field} photo."
    try:
        img = safe_image.open_photo(f.read(), MAX_PIXELS)       # accepted formats only, size checked before any pixel is decoded
    except safe_image.BadPhoto as bad:
        if bad.kind == "size":
            return None, "That photo is too large. Please use a smaller one."
        return None, "Please upload a JPG, PNG or WebP photo."
    img = ImageOps.exif_transpose(img).convert("RGB")      # a sideways phone photo is turned upright before anything is measured
    img.thumbnail((1800, 1800))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return buf.getvalue(), None


def read_hint(field):
    """The camera's outline sent with a photo: JSON [[x, y] x 4], each a fraction of the photo. Anything else (missing, too long, not four finite numbers
    pairs, outside the photo, not convex) is simply no hint. The server still checks the real edges, so a hint can never make a bad photo pass."""
    raw = request.form.get(field)
    if not raw or len(raw) > 300:
        return None
    try:
        pts = json.loads(raw)
        if not isinstance(pts, list) or len(pts) != 4:
            return None
        out = []
        for p in pts:
            if not isinstance(p, list) or len(p) != 2:
                return None
            x, y = float(p[0]), float(p[1])
            if not (math.isfinite(x) and math.isfinite(y)) or not (-0.02 <= x <= 1.02 and -0.02 <= y <= 1.02):
                return None
            out.append([round(x, 4), round(y, 4)])
        return out
    except (ValueError, TypeError):
        return None


def lenient_arg(field):
    """(True,) when the person chose to carry on with this photo although it is blurry / small / under glare, else nothing (the usual call)."""
    return (True,) if request.form.get(field) == "1" else ()


def read_level():
    return request.form.get("level") == "1"


def public_gate(res, side):
    """What the browser may see of one photo's analysis: did it pass, what to retake, and the picture with problems marked."""
    out = {"ok": bool(res.get("ok")), "side": side, "problems": res.get("problems", [])}
    for k in ("outline", "annotated", "leveled", "tilt", "flat", "editor", "quad", "unseen", "soft"):
        if res.get(k):
            out[k] = res[k]
    if res.get("marks") is not None:
        out["marks"] = res["marks"]               # 0 counts: the page must not say "circled" when nothing is
    if res.get("ok"):
        # the numbers only (no pictures): the page sends them back with the person's centering lines to /grade-adjust, so nothing is stored here
        out["measure"] = {k: v for k, v in res.items() if k not in ("outline", "annotated", "flat", "editor", "quad", "problems", "unseen")}
    return out


@bp.route("/grade-photo", methods=["POST"])
@login_required
def grade_photo():
    side = request.form.get("side", "")
    if side not in ("front", "back"):
        return {"error": "side must be front or back"}, 400
    data, err = read_photo("image")
    if err:
        return {"error": err}, 400
    t = time.monotonic()
    res = ml_grade_photo(data, side, read_level(), read_hint("hint"), *lenient_arg("lenient"))
    g.grade_ml_ms = int((time.monotonic() - t) * 1000)
    if res is None:
        return {"error": "Grade check is not available right now. Please try again later."}, 503
    return public_gate(res, side)


@bp.route("/grade-check", methods=["POST"])
@login_required
def grade_check():
    front, err = read_photo("front")
    if err:
        return {"error": err}, 400
    back = None
    if request.files.get("back") is not None:
        back, err = read_photo("back")
        if err:
            return {"error": err}, 400
    t = time.monotonic()
    with ThreadPoolExecutor(max_workers=2) as pool:
        level = read_level()
        f_res = pool.submit(ml_grade_photo, front, "front", level, read_hint("front_hint"), *lenient_arg("front_lenient"))
        b_res = pool.submit(ml_grade_photo, back, "back", level, read_hint("back_hint"), *lenient_arg("back_lenient")) if back else None
        f, b = f_res.result(), (b_res.result() if b_res else None)
    g.grade_ml_ms = int((time.monotonic() - t) * 1000)
    if f is None or (back and b is None):
        return {"error": "Grade check is not available right now. Please try again later."}, 503
    gates = {"front": public_gate(f, "front")}
    if b is not None:
        gates["back"] = public_gate(b, "back")
    if not all(g["ok"] for g in gates.values()):
        return {"ok": False, **gates}
    result = grade_combine.combine(f, b)
    return {"ok": bool(result.get("ok")), "result": result, **gates}


MAX_ADJUST_BYTES = 200_000


@bp.route("/grade-adjust", methods=["POST"])
@login_required
def grade_adjust():
    """JSON {front: {measure, lines, size}, back: {measure, lines, size} | null}. The person moved the centering lines: recompute the centering (and so the
    grade) from them. Lines change centering only; the numbers must be finite, inside the picture and in order, or it is refused. Nothing is stored."""
    if request.content_length and request.content_length > MAX_ADJUST_BYTES:
        return {"error": "That request is too big."}, 413
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("front"), dict):
        return {"error": "Send the front measurements and lines."}, 400
    photos = {}
    try:
        for side in ("front", "back"):
            p = body.get(side)
            if p is None:
                photos[side] = None
                continue
            measure = p.get("measure")
            if not isinstance(measure, dict):
                raise ValueError("measure")
            photos[side] = grade_combine.apply_lines(measure, p["lines"], p.get("size")) if p.get("lines") is not None else measure
        result = grade_combine.combine(photos["front"], photos["back"], body.get("answers"))
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return {"error": "Those lines do not make sense. Move them back into order and try again."}, 400
    return {"ok": bool(result.get("ok")), "result": result}


def init_app(app, *, limiter):
    app.register_blueprint(bp)
    for name, key in (("grade_photo", "photo"), ("grade_check", "check"), ("grade_adjust", "adjust")):
        view = f"grade.{name}"
        app.view_functions[view] = limiter.limit(LIMITS[key])(app.view_functions[view])
