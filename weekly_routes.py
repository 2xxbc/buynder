"""The weekly article: read-only routes that serve the edition files agents/weekly_edition.py writes.
A Flask Blueprint, so app.py only needs two lines to switch it on:

    import weekly_routes
    weekly_routes.init_app(app, limiter=limiter)

Routes (JSON, public, no database):
  GET /weekly/editions        newest first: slug, title, description, week_end, counts (the archive list)
  GET /weekly/latest          the newest edition, or {"edition": null}
  GET /weekly/<YYYY-MM-DD>    one edition (its own address on the site: /weekly/2026-12-26), 404 if there is none

Editions are files: data/weekly/editions/<Saturday's date>.json (set WEEKLY_DIR to move them). Nothing here writes.
"""
import json
import os
import re

from flask import Blueprint

bp = Blueprint("weekly", __name__)
LIMITS = {}
SLUG = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def weekly_dir():
    return os.environ.get("WEEKLY_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "weekly")


def limited(rule):
    def wrap(fn):
        LIMITS[fn.__name__] = rule
        return fn
    return wrap


def init_app(app, *, limiter):
    app.register_blueprint(bp)
    for name, rule in LIMITS.items():
        key = f"weekly.{name}"
        app.view_functions[key] = limiter.limit(rule)(app.view_functions[key])


def read_edition(slug):
    if not SLUG.match(slug):
        return None
    try:
        with open(os.path.join(weekly_dir(), "editions", slug + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def slugs():
    try:
        names = os.listdir(os.path.join(weekly_dir(), "editions"))
    except OSError:
        return []
    return sorted((n[:-5] for n in names if n.endswith(".json") and SLUG.match(n[:-5])), reverse=True)


@bp.route("/weekly/editions")
@limited("120 per minute;5000 per day")
def weekly_editions():
    out = []
    for slug in slugs():
        ed = read_edition(slug)
        if ed:
            out.append({"slug": slug, "title": ed.get("title"), "description": ed.get("description"), "week_end": ed.get("week_end"),
                        "gainers": len(ed.get("gainers", [])), "drops": len(ed.get("drops", []))})
    return {"editions": out}


@bp.route("/weekly/latest")
@limited("120 per minute;5000 per day")
def weekly_latest():
    for slug in slugs():
        ed = read_edition(slug)
        if ed:
            return {"edition": ed}
    return {"edition": None}


@bp.route("/weekly/<slug>")
@limited("120 per minute;5000 per day")
def weekly_one(slug):
    ed = read_edition(slug)
    if ed is None:
        return {"error": "Edition not found."}, 404
    return {"edition": ed}
