import secrets
import json_input
from flask import Flask, request, jsonify, session, g, has_request_context
from flask.sessions import SecureCookieSessionInterface
from flask_cors import CORS
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from flask_limiter import Limiter
from timeutil import utc_iso  # times for the browser, marked UTC
from flask_limiter.util import get_remote_address
import bcrypt
import mysql.connector
import os
import requests
import pytesseract
from PIL import Image
import safe_image
import pt_budget
import password_rules
import security_emails
import io
import re
import ipaddress
import time
from datetime import timedelta
from dotenv import load_dotenv
import tcg_prices
import pt_alert  # DM the owner when PokeTrace requests run low
import session_epoch  # password reset signs out other devices (migration 012)
import login_emails  # welcome email, confirm link and the new-device email (off until a key is set and migration 018 is run)
import password_reset  # the "Forgot password?" emailed link (off until an email key is set)
import scanner_ocr  # reading card photos and graded slab labels
import scan_history  # the scan history log (scan_log table) and the owner-only Recent scans page
import price_rules
from price_rules import (CHECK_MAX_DAYS, CONDITION_KEYS, LOW_DATA_SALES, SALES_WINDOW_DAYS, condition_summary,
                         graded_summary, store_condition_rows)

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,   # JavaScript can't read the session cookie (blocks XSS theft)
    SESSION_COOKIE_SAMESITE="Lax",  # cookie won't be sent on cross-site requests (blocks CSRF)
    SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE", "false").lower() == "true",  # HTTPS-only when true
    # Logins last 30 days. A "permanent" session cookie gets an expiry date, so browsers keep it across
    # reloads and restarts (iPhone Safari drops date-less cookies whenever it unloads the page). Each
    # request pushes the date forward again, so it's 30 days since the last visit.
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=16 * 1024 * 1024,  # refuse uploads/requests over 16 MB (scanner photos are far smaller)
)
# Addresses the API is opened at over plain http while testing on the LAN / Tailscale: localhost, this
# machine's own current LAN/Tailscale addresses and <hostname>.local (read from the system at startup, so a
# new address after a power cut works after a restart), plus DEV_HOSTS from .env (comma-separated, e.g.
# DEV_HOSTS=192.168.1.20,100.x.y.z). No IPs live in the code.
from host_addresses import own_hostnames  # noqa: E402

DEV_HOSTS = ({"localhost"} | own_hostnames()
             | {h.strip().lower() for h in os.getenv("DEV_HOSTS", "").split(",") if h.strip()})

# CORS with credentials so session cookies work cross-origin (dev frontend on :5173, prod build on :5180)
PUBLIC_ORIGINS = {"https://buyndermarket.com", "https://www.buyndermarket.com"}
LAN_ORIGINS = {f"http://{h}:{port}" for h in DEV_HOSTS for port in (5173, 5180)}


def origin_allowed(origin):
    """May a browser page from `origin` make a request that changes things? Our own pages only: the public https site, or (for requests that
    did NOT come through the public tunnel) the LAN/Tailscale dev pages."""
    if origin in PUBLIC_ORIGINS:
        return True
    return origin in LAN_ORIGINS and not via_tunnel()


@app.before_request
def refuse_cross_site_changes():
    """Cross-site request forgery guard: a request that changes something (POST, PUT, PATCH, DELETE) with an Origin header that is not one of our
    own pages is refused. Requests with no Origin header (not from a browser page, or an old browser) are not affected, and neither are reads."""
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        origin = request.headers.get("Origin")
        if origin is not None and not origin_allowed(origin):
            return {"error": "That request came from another website and was refused."}, 403


@app.after_request
def cors_only_public_origins_through_the_tunnel(resp):
    """Through the public tunnel only the public https origins may be answered with CORS permission (the LAN dev origins are for direct requests)."""
    allow = resp.headers.get("Access-Control-Allow-Origin")
    if allow and via_tunnel() and allow not in PUBLIC_ORIGINS:
        for h in ("Access-Control-Allow-Origin", "Access-Control-Allow-Credentials", "Access-Control-Allow-Headers", "Access-Control-Allow-Methods",
                  "Access-Control-Expose-Headers", "Access-Control-Max-Age"):
            resp.headers.pop(h, None)
    return resp


CORS(app, supports_credentials=True,
     origins=[f"http://{h}:{port}" for h in sorted(DEV_HOSTS) for port in (5173, 5180)]
     + ["https://buyndermarket.com", "https://www.buyndermarket.com"])
# The Cloudflare tunnel runs on this machine, so every public request reaches us from loopback.
# Cloudflare puts the real visitor's IP in CF-Connecting-IP (and overwrites any copy a visitor sends),
# so trust that header only when the request came from loopback, i.e. through the tunnel.
TUNNEL_ADDRS = {"127.0.0.1", "::1"}


def client_ip():
    """The visitor's address as a limit key. An IPv6 visitor is counted by their /64 (the block one home or phone line gets), because one person can
    pick any of the billions of addresses inside it and would otherwise dodge every limit. An IPv4-in-IPv6 address counts as the IPv4 address."""
    remote = get_remote_address()
    if remote in TUNNEL_ADDRS:
        forwarded = request.headers.get("CF-Connecting-IP", "").strip()
        try:
            return limit_address(forwarded)
        except ValueError:
            pass
    try:
        return limit_address(remote)
    except ValueError:
        return remote


def limit_address(text):
    ip = ipaddress.ip_address(text)
    if ip.version == 6:
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def via_tunnel():
    """True when the request came from a visitor on the public site, through the Cloudflare tunnel."""
    return get_remote_address() in TUNNEL_ADDRS and "CF-Connecting-IP" in request.headers


class TunnelAwareSessions(SecureCookieSessionInterface):
    """Decides, per request, whether the login cookie gets the Secure flag (browser only sends it over HTTPS).
    Public visitors (through the tunnel) always get Secure. Direct requests to a dev address are plain http,
    so they get a non-Secure cookie or login wouldn't stick. Everything else follows COOKIE_SECURE."""
    def get_cookie_secure(self, app):
        if via_tunnel():
            return True                                    # buyndermarket.com is always HTTPS
        if request.host.split(":")[0].lower() in DEV_HOSTS:
            return False                                   # http://<dev host>:5051 etc. (port stripped)
        return app.config["SESSION_COOKIE_SECURE"]


app.session_interface = TunnelAwareSessions()


@app.before_request
def keep_logins_permanent():
    """Sessions made before 2026-10-24 had no expiry date; upgrade them on their next request."""
    if "_user_id" in session and not session.permanent:
        session.permanent = True


@app.after_request
def no_store(resp):
    """API answers depend on who is logged in, so browsers must never reuse a saved copy: Safari could
    otherwise answer /me from an old copy that says "logged out". A route can still set its own rule."""
    resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.after_request
def api_host_headers(resp):
    """api.buyndermarket.com reaches Flask straight from the tunnel, without Caddy, so the basic safety headers are
    added here. Only for that name: for the site's own /api Caddy already sends them."""
    if request.host.split(":")[0].lower() == "api.buyndermarket.com":
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        if '"scheme":"https"' in request.headers.get("Cf-Visitor", ""):
            resp.headers["Strict-Transport-Security"] = "max-age=15552000"
    return resp


# Rate limiting — caps how often an IP can hit sensitive routes (blocks brute-force)
import shared_limits  # noqa: E402  (registers the shared "buynder-shared://" storage)


def visitor_key():
    """Who a per-minute / per-day limit counts: a logged-in person by ACCOUNT (many people share one venue or phone-network address), a logged-out
    visitor by address. The login, signup and password limits keep counting by address and account as before (they use client_ip directly)."""
    try:
        if current_user.is_authenticated:
            return f"acct:{current_user.get_id()}"
    except Exception:
        pass
    return client_ip()


class AppLimiter(Limiter):
    """The ordinary limiter (counts in memory, per worker) that also drives the shared one: switching it off (tests), or resetting it, does the same to `shared_limiter`."""
    partner = None

    @property
    def enabled(self):
        return self.__dict__.get("_enabled", True)

    @enabled.setter
    def enabled(self, value):
        self.__dict__["_enabled"] = value
        if self.partner is not None:
            self.partner.enabled = value

    def reset(self):
        super().reset()
        if self.partner is not None:
            self.partner.reset()


limiter = AppLimiter(
    visitor_key,            # logged-in people count per account, visitors per real IP
    app=app,
    default_limits=[],    # no global cap; we limit specific routes only
    storage_uri="memory://",
)

# The limits that protect ACCOUNTS (failed logins per account and per address, signup, forgot / reset password, change password, delete-account
# password tries) are counted in MySQL so the 3 gunicorn workers share one count and a restart does not reset it (migration 020; until it is run,
# these count in memory per worker exactly like before). See shared_limits.py.
shared_limiter = Limiter(client_ip, app=app, default_limits=[], storage_uri="buynder-shared://")
limiter.partner = shared_limiter

# --- Flask-Login setup ---
login_manager = LoginManager()
login_manager.init_app(app)

class User(UserMixin):
    def __init__(self, id, username, email):
        self.id = id
        self.username = username
        self.email = email

@login_manager.user_loader
def load_user(user_id):
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        row = session_epoch.load_row(cursor, user_id)
    finally:
        cursor.close()
        conn.close()
    if row:
        # A login made before the last password reset carries an older number: treat it as logged out
        if not session_epoch.cookie_is_current(session.get("epoch"), row.get("session_epoch")):
            return None
        return User(row["id"], row["username"], row["email"])
    return None

# Return JSON 401 instead of redirecting when not logged in
@login_manager.unauthorized_handler
def unauthorized():
    return {"error": "Not authenticated"}, 401

db_config = {
    "host": os.getenv("DB_HOST"),
    "user": os.getenv("DB_USER"),
    "password": os.getenv("DB_PASSWORD"),
    "database": os.getenv("DB_NAME"),
    "connection_timeout": 5,     # seconds to wait for the database to answer a connect (without it a hung database holds a worker until the OS gives up)
}
shared_limits.configure(db_config, app.secret_key)    # the shared login / signup / password limits read the table from here (migration 020)

POKEMON_TCG_API_KEY = os.getenv("POKEMON_TCG_API_KEY")
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL")


def send_discord_alert(title, description, image_url=None, color=0xED4245):
    if not DISCORD_WEBHOOK_URL:
        return False

    embed = {
        "title": title,
        "description": description,
        "color": color
    }

    if image_url:
        embed["thumbnail"] = {"url": image_url}

    try:
        response = requests.post(DISCORD_WEBHOOK_URL, json={"embeds": [embed]}, timeout=10)
        return response.status_code == 204
    except Exception as e:
        print(f"Discord alert failed: {e}")
        return False

def server_error(where):
    """Log the real exception (see `journalctl -u buynder-api`) and give the browser a generic message,
    so database and upstream error details never reach the public."""
    app.logger.exception("%s failed", where)
    return "Something went wrong. Please try again."


# Upload over MAX_CONTENT_LENGTH → a JSON error the scanner can show, instead of Flask's HTML page
@app.errorhandler(413)
def too_large(e):
    return {"error": "That photo is too big. Please use one under 16 MB."}, 413


# Rate limit hit → JSON the frontend can show (Flask-Limiter's default is an HTML page)
@app.errorhandler(429)
def too_many(e):
    # Counted by agents/ops_report.py (path only, never who)
    app.logger.warning("rate limit hit on %s", request.path)
    return {"error": "Too many tries. Please wait a bit and try again."}, 429


# ---- "last seen" for the ops report's active-user count (migration 002_users_last_seen.sql) ----
_LAST_SEEN = {"on": None, "checked": 0}  # whether users.last_seen exists; "no" is re-checked every 10 minutes


@app.before_request
def touch_last_seen():
    """Record when a logged-in user was last active, at most once every 5 minutes per session.
    Does nothing until the migration has added users.last_seen (picked up within 10 minutes, no restart)."""
    if not current_user.is_authenticated:
        return
    now = time.time()
    if _LAST_SEEN["on"] is False and now - _LAST_SEEN["checked"] < 600:
        return
    if now - session.get("seen_at", 0) < 300:
        return
    session["seen_at"] = now
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        if not _LAST_SEEN["on"]:
            cursor.execute("SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() "
                           "AND table_name = 'users' AND column_name = 'last_seen'")
            _LAST_SEEN.update(on=cursor.fetchone()[0] > 0, checked=now)
        if _LAST_SEEN["on"]:
            cursor.execute("UPDATE users SET last_seen = NOW() WHERE id = %s", (current_user.id,))
            conn.commit()
        cursor.close()
        conn.close()
    except Exception:
        app.logger.warning("last_seen update failed")  # never block the actual request


@app.route("/")
def home():
    return "PokeMarket backend is running!"


@app.route("/all-cards")
@login_required
def all_cards():
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        cursor.execute("""
            SELECT p.id, p.name, p.set_name, p.image_url, p.poketrace_id,
                   (SELECT price FROM price_history 
                    WHERE product_id = p.id 
                    ORDER BY recorded_at DESC LIMIT 1) AS latest_price
            FROM products p
            WHERE p.user_id = %s AND p.on_watchlist = 1
            ORDER BY p.created_at DESC
        """, (current_user.id,))
        cards = cursor.fetchall()
        cursor.close()
        conn.close()
        return {"cards": cards}
    except Exception:
        return server_error("all_cards")


@app.route("/delete-card/<int:product_id>", methods=["DELETE"])
@login_required
def delete_card(product_id):
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()

        # Verify ownership first
        cursor.execute("SELECT user_id FROM products WHERE id = %s", (product_id,))
        owner = cursor.fetchone()
        if not owner or owner[0] != current_user.id:
            cursor.close()
            conn.close()
            return {"success": False, "error": "Not found"}, 404

        # "Remove from watchlist" used to delete the card outright, taking its collection and sold rows
        # with it. If the card is still in the collection or sold history, only take it off the watchlist.
        cursor.execute("SELECT EXISTS(SELECT 1 FROM collection WHERE product_id = %s) OR "
                       "EXISTS(SELECT 1 FROM sold WHERE product_id = %s)", (product_id, product_id))
        if cursor.fetchone()[0]:
            cursor.execute("UPDATE products SET on_watchlist = 0 WHERE id = %s", (product_id,))
            conn.commit()
            cursor.close()
            conn.close()
            return {"success": True, "kept": True}

        if table_exists(cursor, "price_alerts"):
            cursor.execute("DELETE FROM price_alerts WHERE product_id = %s AND user_id = %s", (product_id, current_user.id))

        cursor.execute("DELETE FROM price_history WHERE product_id = %s", (product_id,))
        cursor.execute("DELETE FROM alerts WHERE product_id = %s", (product_id,))
        if table_exists(cursor, "product_condition_prices"):
            cursor.execute("DELETE FROM product_condition_prices WHERE product_id = %s", (product_id,))
        cursor.execute("DELETE FROM products WHERE id = %s", (product_id,))

        conn.commit()
        cursor.close()
        conn.close()

        return {"success": True, "kept": False}
    except Exception:
        return {"success": False, "error": server_error("delete_card")}


@app.route("/price-history/<int:product_id>")
@limiter.limit("120 per minute;5000 per day")
def price_history(product_id):
    try:
        import json
        from datetime import datetime
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        
        # Try PokeTrace history first (preferred — up to 365 days of daily data)
        cursor.execute(
            "SELECT poketrace_history, justtcg_history FROM products WHERE id = %s",
            (product_id,)
        )
        row = cursor.fetchone()
        
        history = []
        
       # Source 1: PokeTrace (preferred) — TCGPlayer source only, dedupe by date
        if row and row.get("poketrace_history"):
            raw = row["poketrace_history"]
            pt_history = json.loads(raw) if isinstance(raw, str) else raw
            tcg_only = {}  # date -> point (TCGPlayer source only)
            for point in pt_history:
                if point.get("source") != "tcgplayer":
                    continue  # Skip eBay & other sources
                date_str = point.get("date")
                price_val = point.get("median7d") or point.get("avg") or point.get("low") or point.get("high")
                if date_str is None or price_val is None:
                    continue
                # If a date somehow shows up twice from tcgplayer, last one wins
                tcg_only[date_str] = {
                    "price": float(price_val),
                    "recorded_at": date_str + "T00:00:00"
                }
            history = sorted(tcg_only.values(), key=lambda h: h["recorded_at"])
        
        # Source 2: JustTCG history (legacy — fallback if no PokeTrace data)
        if not history and row and row.get("justtcg_history"):
            raw = row["justtcg_history"]
            jt_history = json.loads(raw) if isinstance(raw, str) else raw
            for point in jt_history:
                # JustTCG shape: {"p": 384.18, "t": 1778803200}
                if point.get("p") is None or point.get("t") is None:
                    continue
                history.append({
                    "price": float(point["p"]),
                    "recorded_at": datetime.utcfromtimestamp(point["t"]).isoformat()
                })
        
        # Source 3: Local price_history table (last-ditch fallback)
        if not history:
            cursor.execute("""
                SELECT price, recorded_at 
                FROM price_history 
                WHERE product_id = %s 
                ORDER BY recorded_at ASC
            """, (product_id,))
            history = cursor.fetchall()
            for h in history:
                if hasattr(h["recorded_at"], "isoformat"):
                    h["recorded_at"] = h["recorded_at"].isoformat()
                h["price"] = float(h["price"])
        
        cursor.close()
        conn.close()

        # Gate: logged-out visitors only get the last 30 days
        if not current_user.is_authenticated:
            from datetime import timedelta
            cutoff = (datetime.now() - timedelta(days=30)).isoformat()
            history = [h for h in history if h.get("recorded_at", "") >= cutoff]

        return {"history": history}
    except Exception:
        return {"error": server_error("price_history")}, 500

@app.route("/signal/<int:product_id>")
@limiter.limit("120 per minute;5000 per day")
def get_signal(product_id):
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT price, recorded_at 
            FROM price_history 
            WHERE product_id = %s 
            ORDER BY recorded_at ASC
        """, (product_id,))

        history = cursor.fetchall()
        cursor.close()
        conn.close()

        if len(history) < 3:
            return {"signal": "WATCH", "reason": "Not enough data yet"}

        prices = [float(h["price"]) for h in history]
        current = prices[-1]
        oldest = prices[0]
        all_time_high = max(prices)

        recent_7 = prices[-7:] if len(prices) >= 7 else prices
        avg_7 = sum(recent_7) / len(recent_7)

        change_pct = ((current - oldest) / oldest) * 100
        near_high = (current / all_time_high) >= 0.95
        above_avg = current > avg_7

        if near_high and change_pct > 15:
            signal = "SELL"
            reason = "Near all-time high, strong uptrend. Lock in gains."
        elif change_pct > 10 and above_avg:
            signal = "HOLD"
            reason = "Trending up, above 7-day average. Let it ride."
        elif change_pct < -10:
            signal = "BUY"
            reason = "Price dropped. Possible good entry point."
        else:
            signal = "HOLD"
            reason = "Stable. No strong signal either way."

        return {
            "signal": signal,
            "reason": reason,
            "change_pct": round(change_pct, 2),
            "current": current,
            "all_time_high": all_time_high
        }
    except Exception:
        return {"error": server_error("get_signal")}


# ---- Price paid: "unknown" is not the same as $0 ----
# A card added without a purchase price has NO cost basis; counting it as $0 made its whole
# value look like profit. Once collection.price_paid allows NULL (migration 004), NULL means
# "unknown" and 0 means "really paid $0" (a gift, a pack pull). Before that, the column can't
# hold "unknown", so a stored 0 is treated as unknown.
_PAID_NULLABLE = False


def paid_nullable(cursor):
    """True when collection.price_paid accepts NULL. Cached once true (it never goes back)."""
    global _PAID_NULLABLE
    if not _PAID_NULLABLE:
        cursor.execute("""
            SELECT IS_NULLABLE FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'collection' AND COLUMN_NAME = 'price_paid'
        """)
        row = cursor.fetchone()
        value = row["IS_NULLABLE"] if isinstance(row, dict) else (row[0] if row else None)
        _PAID_NULLABLE = value == "YES"
    return _PAID_NULLABLE


def known_paid(value, nullable):
    """The price paid as a float, or None when it's unknown."""
    if value is None:
        return None
    paid = float(value)
    if paid == 0 and not nullable:
        return None
    return paid


# ---- Current value: each card at its own condition's honest price (migration 001) ----
# Order: the item's own condition, then Near Mint (labelled), then no price at all. A price only exists when
# that condition had a real sale in the last 30 days (price_rules.py), and a row checked more than
# CHECK_MAX_DAYS ago is ignored. A card with no price is left out of the value and P&L, and counted.
# Before migration 001 there are no rows, so cards keep the old value: the latest Near Mint price.
# {hint} is FORCE INDEX (product_id) when that index exists: left to itself MySQL read the WHOLE price_history table for every
# card (2,000 cards: 22 s; with the index 0.08 s). It is only added after checking the index is there, so a database where
# it has another name keeps working (just slowly) instead of failing.
LEGACY_PRICE_SQL = ("(SELECT price FROM price_history{hint} WHERE product_id = {p} "
                    "ORDER BY recorded_at DESC LIMIT 1) AS legacy_price")


_PH_HINT = {}


def price_history_hint(cursor):
    """' FORCE INDEX (product_id)' if price_history has that index, else ''. Remembered per worker once it was seen."""
    if "v" not in _PH_HINT:
        try:
            cursor.execute("SHOW INDEX FROM price_history WHERE Key_name = 'product_id'")
            _PH_HINT["v"] = " FORCE INDEX (product_id)" if cursor.fetchall() else ""
        except Exception:
            return ""                                                   # table missing or no rights: no hint, try again next time
    return _PH_HINT["v"]


_SIGNS_OK = {"yes": False, "checked": 0.0}


def signs_supported(cursor=None):
    """True once the LP+/LP- database change (017) has been made: collection.condition_sign and product_lp_sign_prices exist.
    Until then every picker shows only the five normal conditions. Remembered once true; asked again at most every 30 s while false."""
    if _SIGNS_OK["yes"]:
        return True
    if time.time() - _SIGNS_OK["checked"] < 30:
        return False
    own = cursor is None
    conn = None
    try:
        if own:
            conn = mysql.connector.connect(**db_config)
            cursor = conn.cursor()
        ok = (column_exists(cursor, "collection", "condition_sign") and table_exists(cursor, "product_lp_sign_prices")
              and column_exists(cursor, "trade_offer_items", "condition_sign"))
    except Exception:
        return False
    finally:
        if own and conn is not None:
            conn.close()
    _SIGNS_OK["checked"] = time.time()
    _SIGNS_OK["yes"] = bool(ok)
    return bool(ok)


def value_sql(cursor, product_col, condition_col):
    """(select columns, joins) for valuing collection rows. Returns (sql, sql, honest?)."""
    legacy = LEGACY_PRICE_SQL.format(p=product_col, hint=price_history_hint(cursor))
    if tcg_prices.table_ready(cursor):        # + TCGplayer Market (migration 007), 3 days fresh at most
        legacy += ", " + tcg_prices.market_sql(product_col)
    if not table_exists(cursor, "product_condition_prices"):
        return legacy, "", False
    fresh = f"INTERVAL {CHECK_MAX_DAYS} DAY"
    joins = (f"LEFT JOIN product_condition_prices own ON own.product_id = {product_col} "
             f"AND own.card_condition = COALESCE({condition_col}, 'NEAR_MINT') AND own.checked_at >= NOW() - {fresh} "
             f"LEFT JOIN product_condition_prices nm ON nm.product_id = {product_col} "
             f"AND nm.card_condition = 'NEAR_MINT' AND nm.checked_at >= NOW() - {fresh}")
    cols = ("own.price AS own_price, own.status AS own_status, own.sales_30d AS own_sales, "
            "nm.price AS nm_price, nm.status AS nm_status, nm.sales_30d AS nm_sales, " + legacy)
    if signs_supported(cursor):               # LP+ / LP- (migration 017): the sign itself, and its own price row when the 5 AM job made one
        sign_col = condition_col.replace("card_condition", "condition_sign")
        joins += (f" LEFT JOIN product_lp_sign_prices sg ON sg.product_id = {product_col} AND sg.sign = {sign_col} "
                  f"AND {condition_col} = 'LIGHTLY_PLAYED' AND sg.checked_at >= NOW() - {fresh}")
        cols += (f", {sign_col} AS condition_sign, sg.sign AS sg_sign, sg.price AS sg_price, sg.status AS sg_status, sg.reason AS sg_reason, "
                 "sg.source AS sg_source, sg.upper_avg AS sg_upper_avg, sg.upper_sales AS sg_upper_sales, sg.lower_avg AS sg_lower_avg, "
                 "sg.lower_sales AS sg_lower_sales, sg.grouped AS sg_grouped")
    return cols, joins, True


def _sign_row(item):
    """Take the sg_* columns off a collection row; the stored plus/minus result, or None."""
    row = {k[3:]: item.pop(k, None) for k in ("sg_sign", "sg_price", "sg_status", "sg_reason", "sg_source", "sg_upper_avg", "sg_upper_sales",
                                              "sg_lower_avg", "sg_lower_sales", "sg_grouped")}
    return row if row.get("sign") else None


def value_item(item, honest):
    """Set current_price, price_condition, price_status and price_sales_30d on a collection row.
    price_status: ok / low (shown, "Low data") / none (no sale in 30 days) / unchecked (not looked up yet);
    None before migration 001 (old behaviour). current_price None = no honest price."""
    legacy = item.pop("legacy_price", None)
    own_price, own_status, own_sales = (item.pop(k, None) for k in ("own_price", "own_status", "own_sales"))
    nm_price, nm_status, nm_sales = (item.pop(k, None) for k in ("nm_price", "nm_status", "nm_sales"))
    sign_row = _sign_row(item)
    tcg = item.pop("tcg_market", None)   # TCGplayer Market: one price per printing, no per-condition prices
    own_cond = item.get("card_condition") or "NEAR_MINT"
    item["price_source"] = "PokeTrace"
    if tcg is not None and own_cond == "NEAR_MINT":
        # Near Mint cards: TCGplayer Market is the price
        item.update(current_price=float(tcg), price_condition="NEAR_MINT", price_status=None, price_sales_30d=None,
                    price_source="TCGplayer Market")
    elif honest and own_price is not None:
        item.update(current_price=float(own_price), price_condition=own_cond,
                    price_status=own_status, price_sales_30d=own_sales)
    elif tcg is not None:
        # Another condition with no honest price of its own: TCGplayer Market, marked "market (NM)" by the page
        item.update(current_price=float(tcg), price_condition="NEAR_MINT", price_status=None, price_sales_30d=None,
                    price_source="TCGplayer Market")
    elif not honest:
        item.update(current_price=float(legacy) if legacy is not None else None, price_condition="NEAR_MINT",
                    price_status=None, price_sales_30d=None)
    elif nm_price is not None:
        item.update(current_price=float(nm_price), price_condition="NEAR_MINT", price_status=nm_status,
                    price_sales_30d=nm_sales)
    else:
        item.update(current_price=None, price_condition=None,
                    price_status="none" if (own_status or nm_status) else "unchecked", price_sales_30d=None)
    sign = item.get("condition_sign")
    if sign and own_cond == "LIGHTLY_PLAYED":
        # A hand-picked plus/minus: its own price when the 5 AM job made one, else the plain Lightly played price AND a plain-words reason
        res = price_rules.sign_from_row(sign_row)
        if res and res["status"] in ("ok", "low", "between") and res["price"] is not None:
            item.update(current_price=res["price"], price_condition="LIGHTLY_PLAYED", price_status=res["status"] if res["status"] in ("ok", "low") else None,
                        price_sales_30d=None, price_source="PokeTrace")
            item["price_note"] = price_rules.sign_note(res)
        else:
            # No price of its own: say what the page REALLY shows (plain Lightly played, the Near mint / TCGplayer Market price, or nothing)
            if item["current_price"] is None:
                showing = "none"
            elif item.get("price_source") == "TCGplayer Market":
                showing = "market"
            elif item.get("price_condition") == "LIGHTLY_PLAYED":
                showing = "plain"
            else:
                showing = "nm"
            if res:
                item["price_note"] = price_rules.sign_note(res, showing)
            else:
                shown = {"plain": "the plain Lightly played price is shown.", "nm": "the Near mint price is shown, because plain Lightly played has no recent sales.",
                         "market": "the TCGplayer Market price (Near mint) is shown, because plain Lightly played has no recent sales.",
                         "none": "no price is shown, because plain Lightly played has no recent sales."}[showing]
                item["price_note"] = "The plus or minus price is worked out by the 5 AM check. Until then " + shown
    return item


def parse_paid(raw):
    """Read a price paid sent by the browser. Returns (value, error); value None = left blank."""
    if raw is None or (isinstance(raw, str) and raw.strip() == ""):
        return None, None
    if isinstance(raw, str):
        raw = read_money_text(raw)          # 1,250 and 12,5 read by the same rule as everywhere (None = not a number)
    try:
        paid = round(float(raw), 2)
    except (TypeError, ValueError):
        return None, "Price paid must be a number"
    if paid != paid or paid < 0 or paid > 1_000_000:  # paid != paid catches NaN
        return None, "Price paid must be between $0 and $1,000,000"
    return paid, None


import re as _re

_GROUPED = _re.compile(r"\d{1,3}(,\d{3})+(\.\d+)?")
_DECIMAL_COMMA = _re.compile(r"\d+,\d{1,2}")
_PLAIN = _re.compile(r"\d+(\.\d+)?|\.\d+")


def read_money_text(text):
    """The ONE rule for money typed by a person (the page uses the same; tests/fixtures/money_cases.json holds the cases for both).
    Commas that split proper groups of three are thousands separators; ONE comma and one or two digits with no dot is the decimal sign;
    anything else with a comma is refused, never guessed. Returns the plain number text, or None when it is not a number."""
    t = _re.sub(r"[$\s]", "", str(text))
    if "," not in t:
        clean = t
    elif _GROUPED.fullmatch(t):
        clean = t.replace(",", "")
    elif _DECIMAL_COMMA.fullmatch(t):
        clean = t.replace(",", ".")
    else:
        return None
    return clean if _PLAIN.fullmatch(clean) else None


def parse_sale_price(raw):
    """Read a sale price typed by a person. Returns (value, error). Blank is NOT $0: the person must say what it sold for (0 is fine for a gift)."""
    if raw is None or isinstance(raw, bool) or (isinstance(raw, str) and raw.strip() == ""):
        return None, "Enter the price you sold it for (0 if you gave it away)"
    if isinstance(raw, str):
        raw = read_money_text(raw)
        if raw is None:
            return None, "Sale price must be a number"
    try:
        value = round(float(raw), 2)
    except (TypeError, ValueError):
        return None, "Sale price must be a number"
    if value != value or value < 0 or value > 1_000_000:    # value != value catches NaN
        return None, "Sale price must be between $0 and $1,000,000"
    return value, None


def read_sign(data, condition):
    """(sign, error) from a request body: "sign" is "+" or "-" (or missing/null = plain). Only Lightly played can have one."""
    sign = data.get("sign")
    if sign in (None, ""):
        return None, None
    if sign not in price_rules.SIGNS:
        return None, "The sign must be plus or minus."
    if condition != "LIGHTLY_PLAYED":
        return None, "Only Lightly played can be plus or minus."
    return sign, None


def tcg_market_of(cursor, poketrace_id):
    """TCGplayer Market of a card from our own tables (what a Near mint copy is valued at), or None. Never a request to anyone.
    Uses its own dictionary cursor, so the caller's cursor (and its unread rows) is left alone."""
    try:
        own = cursor._connection.cursor(dictionary=True)
        try:
            return tcg_prices.market_for_card(own, poketrace_id)
        finally:
            own.close()
    except Exception:
        return None


def price_sign_from_cache(cursor, product_ids):
    """Make the plus/minus price of these saved cards right away from the 6-hour price cache (no PokeTrace call). Best effort: when the cache is
    empty the 5 AM check does it. Needs the sign table."""
    from datetime import datetime, timezone
    try:
        cursor.execute(f"SELECT id, poketrace_id FROM products WHERE id IN ({','.join(['%s'] * len(product_ids))})", tuple(product_ids))
        for row in cursor.fetchall():
            pid, ptid = (row["id"], row["poketrace_id"]) if isinstance(row, dict) else (row[0], row[1])
            hit = read_price_cache(ptid) if ptid else None
            if hit and hit.get("counts_available"):
                price_rules.store_sign_rows(cursor, pid, price_rules.SIGNS, hit["conditions"], datetime.now(timezone.utc).date(),
                                            nm_market=tcg_market_of(cursor, ptid))
    except Exception:
        app.logger.warning("could not price plus/minus from the cache")


@app.route("/add-to-collection/<int:product_id>", methods=["POST"])
@login_required
def add_to_collection(product_id):
    data = json_input.body()
    try:
        quantity = int(data.get("quantity", 1))
    except (TypeError, ValueError):
        quantity = 0
    if not 1 <= quantity <= 999:
        return {"success": False, "error": "Quantity must be a whole number from 1 to 999"}, 400
    price_paid, error = parse_paid(data.get("price_paid"))
    if error:
        return {"success": False, "error": error}, 400
    priority = data.get("priority", "normal")
    if priority not in ("normal", "high"):
        priority = "normal"
    from_watchlist = bool(data.get("from_watchlist"))  # "Move to collection": also take it off the watchlist
    card_condition = data.get("condition", "NEAR_MINT")
    valid = {"NEAR_MINT", "LIGHTLY_PLAYED", "MODERATELY_PLAYED", "HEAVILY_PLAYED", "DAMAGED"}
    if card_condition not in valid:
        card_condition = "NEAR_MINT"
    sign, sign_error = read_sign(data, card_condition)
    if sign_error:
        return {"success": False, "error": sign_error}, 400
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        if sign and not signs_supported(cursor):
            cursor.close()
            conn.close()
            return {"success": False, "error": "Plus and minus are not available yet."}, 400
        # Only your own saved cards (every save goes through /save-card-poketrace under your account)
        cursor.execute("SELECT id FROM products WHERE id = %s AND user_id = %s", (product_id, current_user.id))
        if cursor.fetchone() is None:
            cursor.close()
            conn.close()
            return {"success": False, "error": "Card not found"}, 404
        if price_paid is None and not paid_nullable(cursor):
            price_paid = 0  # column can't hold "unknown" yet; 0 is read back as unknown
        if signs_supported(cursor):
            cursor.execute(
                "INSERT INTO collection (user_id, product_id, quantity, price_paid, priority, card_condition, condition_sign) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (current_user.id, product_id, quantity, price_paid, priority, card_condition, sign)
            )
        else:
            cursor.execute(
                "INSERT INTO collection (user_id, product_id, quantity, price_paid, priority, card_condition) VALUES (%s, %s, %s, %s, %s, %s)",
                (current_user.id, product_id, quantity, price_paid, priority, card_condition)
            )
        if sign:
            price_sign_from_cache(cursor, [product_id])
        if from_watchlist:
            cursor.execute("UPDATE products SET on_watchlist = 0 WHERE id = %s AND user_id = %s",
                           (product_id, current_user.id))
        conn.commit()
        cursor.close()
        conn.close()
        return {"success": True}
    except Exception:
        return {"success": False, "error": server_error("add_to_collection")}

@app.route("/remove-from-collection/<int:collection_id>", methods=["DELETE"])
@login_required
def remove_from_collection(collection_id):
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()

        cursor.execute("DELETE FROM collection WHERE id = %s AND user_id = %s", (collection_id, current_user.id))
        removed = cursor.rowcount
        conn.commit()
        cursor.close()
        conn.close()

        if not removed:        # not there (already removed in another tab, or not yours): say so, the page just refreshes
            return {"success": False, "error": "That card is not in your collection any more."}, 404
        return {"success": True}
    except Exception:
        return {"success": False, "error": server_error("remove_from_collection")}, 500


@app.route("/update-price-paid/<int:collection_id>", methods=["POST"])
@login_required
@limiter.limit("60 per minute")
def update_price_paid(collection_id):
    """Set (or clear) what the user paid for one collection item. Body: {"price_paid": 12.5 | null}."""
    data = json_input.body()
    price_paid, error = parse_paid(data.get("price_paid"))
    if error:
        return {"success": False, "error": error}, 400
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        # Only the owner's own items (same answer for "not yours" and "doesn't exist")
        cursor.execute("SELECT id FROM collection WHERE id = %s AND user_id = %s", (collection_id, current_user.id))
        if cursor.fetchone() is None:
            cursor.close()
            conn.close()
            return {"success": False, "error": "Card not found in your collection"}, 404
        nullable = paid_nullable(cursor)
        if price_paid is None and not nullable:
            price_paid = 0
        cursor.execute("UPDATE collection SET price_paid = %s WHERE id = %s AND user_id = %s",
                       (price_paid, collection_id, current_user.id))
        conn.commit()
        cursor.close()
        conn.close()
        return {"success": True, "price_paid": known_paid(price_paid, nullable)}
    except Exception:
        return {"success": False, "error": server_error("update_price_paid")}


@app.route("/bulk-update-collection", methods=["POST"])
@login_required
@limiter.limit("20 per minute")
def bulk_update_collection():
    """Change the price paid and/or the condition of several collection items at once.
    Body: {"ids": [collection ids], "price_paid": 12.5 | null (optional), "condition": "LIGHTLY_PLAYED" (optional)}.
    Only the caller's own items are touched; ids that aren't theirs are simply not counted."""
    data = json_input.body()
    ids = data.get("ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 200 or not all(isinstance(i, int) and not isinstance(i, bool) for i in ids):
        return {"success": False, "error": "Pick between 1 and 200 cards"}, 400
    ids = sorted(set(ids))
    sets, args = [], []
    if "condition" in data:
        if data["condition"] not in CONDITION_KEYS:
            return {"success": False, "error": "Unknown condition"}, 400
        sets.append("card_condition = %s")
        args.append(data["condition"])
    sign, sign_error = read_sign(data, data.get("condition")) if "condition" in data else (None, None)
    if sign_error:
        return {"success": False, "error": sign_error}, 400
    if "sign" in data and "condition" not in data and data["sign"] not in (None, ""):
        return {"success": False, "error": "Pick Lightly played to give it a plus or minus."}, 400
    price_paid = None
    if "price_paid" in data:
        price_paid, error = parse_paid(data["price_paid"])
        if error:
            return {"success": False, "error": error}, 400
    if not sets and "price_paid" not in data:
        return {"success": False, "error": "Nothing to change"}, 400
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        if "price_paid" in data:
            if price_paid is None and not paid_nullable(cursor):
                price_paid = 0                      # before migration 004 "unknown" is stored as 0
            sets.append("price_paid = %s")
            args.append(price_paid)
        marks = ",".join(["%s"] * len(ids))
        if sign and not signs_supported(cursor):
            cursor.close()
            conn.close()
            return {"success": False, "error": "Plus and minus are not available yet."}, 400
        if "condition" in data and signs_supported(cursor):
            sets.append("condition_sign = %s")           # the sign always follows the condition chosen here: plain LP, or anything else, clears it
            args.append(sign)
        cursor.execute(f"UPDATE collection SET {', '.join(sets)} WHERE user_id = %s AND id IN ({marks})",
                       (*args, current_user.id, *ids))
        updated = cursor.rowcount
        if sign:
            cursor.execute(f"SELECT DISTINCT product_id FROM collection WHERE user_id = %s AND id IN ({marks})", (current_user.id, *ids))
            price_sign_from_cache(cursor, [r[0] for r in cursor.fetchall()])
        conn.commit()
        cursor.close()
        conn.close()
        return {"success": True, "updated": updated}
    except Exception:
        return {"success": False, "error": server_error("bulk_update_collection")}, 500


@app.route("/collection")
@login_required
def get_collection():
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        value_cols, value_joins, honest = value_sql(cursor, "p.id", "c.card_condition")
        cursor.execute(f"""
            SELECT
                c.id AS collection_id,
                c.quantity,
                c.price_paid,
                c.priority,
                c.card_condition,
                c.date_added,
                p.id AS product_id,
                p.poketrace_id,
                p.name,
                p.set_name,
                p.image_url,
                {value_cols}
            FROM collection c
            JOIN products p ON c.product_id = p.id
            {value_joins}
            WHERE c.user_id = %s
            ORDER BY c.date_added DESC
        """, (current_user.id,))

        items = cursor.fetchall()

        nullable = paid_nullable(cursor)
        total_paid = 0
        total_value = 0
        pnl_value = 0     # P&L compares like with like: only cards with BOTH a known price paid and a price now
        pnl_paid = 0
        unpriced = 0      # no known price paid
        no_price = 0      # no honest price now (no sale in 30 days, or not checked yet)

        for item in items:
            value_item(item, honest)  # its own condition's price, Near Mint fallback, or none
            qty = item["quantity"] or 1
            paid = known_paid(item["price_paid"], nullable)
            current = item["current_price"]
            item["price_paid"] = paid
            item["total_paid"] = paid * qty if paid is not None else None
            if paid is None:
                unpriced += 1
            else:
                total_paid += paid * qty
            if current is None:
                item["total_value"] = None
                item["profit_loss"] = None
                no_price += 1
                continue
            item["total_value"] = current * qty
            total_value += current * qty
            if paid is None:
                item["profit_loss"] = None
            else:
                item["profit_loss"] = (current - paid) * qty
                pnl_paid += paid * qty
                pnl_value += current * qty

        cursor.close()
        conn.close()

        return {
            "items": items,
            "stats": {
                "total_paid": round(total_paid, 2),
                "total_value": round(total_value, 2),
                "unrealized_pnl": round(pnl_value - pnl_paid, 2),
                "unpriced_count": unpriced,
                "no_price_count": no_price,
                "zero_means_unknown": not nullable,  # before migration 004 a $0 can't be stored as "really $0"
            }
        }
    except Exception:
        return {"error": server_error("get_collection")}


@app.route("/mark-sold/<int:collection_id>", methods=["POST"])
@login_required
def mark_sold(collection_id):
    """Sell N copies from a stack (N defaults to 1): each sold copy is its own row in `sold` at the price per card, the rest stays in the collection with its price
    paid. One transaction with the collection row locked, so two clicks (or two tabs) can never sell the same copy twice."""
    data = json_input.body()
    sale_price, error = parse_sale_price(data.get("sale_price"))
    if error:
        return {"success": False, "error": error}, 400
    raw_qty = data.get("quantity", 1)
    if isinstance(raw_qty, bool) or not (isinstance(raw_qty, int) or (isinstance(raw_qty, str) and raw_qty.strip().isdigit())):
        return {"success": False, "error": "How many you sold must be a whole number"}, 400
    sell_qty = int(raw_qty)
    platform = str(data.get("platform") or "")[:100]
    notes = str(data.get("notes") or "")[:2000]

    conn = None
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT product_id, quantity, price_paid FROM collection WHERE id = %s AND user_id = %s FOR UPDATE", (collection_id, current_user.id))
        item = cursor.fetchone()

        if not item:
            conn.rollback()
            return {"success": False, "error": "That card is not in your collection any more. Refresh the page."}, 404
        have = int(item["quantity"] or 1)
        if not 1 <= sell_qty <= have:
            conn.rollback()
            return {"success": False, "error": f"You have {have} of these. Enter a number from 1 to {have}."}, 400

        for _ in range(sell_qty):
            cursor.execute(
                "INSERT INTO sold (user_id, product_id, sale_price, platform, notes) VALUES (%s, %s, %s, %s, %s)",
                (current_user.id, item["product_id"], sale_price, platform, notes)
            )
        if sell_qty == have:
            cursor.execute("DELETE FROM collection WHERE id = %s AND user_id = %s", (collection_id, current_user.id))
        else:
            cursor.execute("UPDATE collection SET quantity = quantity - %s WHERE id = %s AND user_id = %s", (sell_qty, collection_id, current_user.id))

        conn.commit()
        return {"success": True, "sold": sell_qty, "left": have - sell_qty}
    except Exception:
        if conn is not None:
            try:
                conn.rollback()
            except Exception:
                pass
        return {"success": False, "error": server_error("mark_sold")}, 500
    finally:
        if conn is not None:
            conn.close()


@app.route("/sold")
@login_required
def get_sold():
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT 
                s.id AS sold_id,
                s.sale_price,
                s.platform,
                s.notes,
                s.sold_at,
                p.id AS product_id,
                p.poketrace_id,
                p.name,
                p.set_name,
                p.image_url
            FROM sold s
            JOIN products p ON s.product_id = p.id
            WHERE s.user_id = %s
            ORDER BY s.sold_at DESC
        """, (current_user.id,))

        items = cursor.fetchall()

        total_sold = sum(float(item["sale_price"] or 0) for item in items)

        cursor.close()
        conn.close()

        return {
            "items": items,
            "stats": {
                "total_sold": round(total_sold, 2),
                "count": len(items)
            }
        }
    except Exception:
        return {"error": server_error("get_sold")}


@app.route("/portfolio")
@login_required
def portfolio():
    try:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)

        value_cols, value_joins, honest = value_sql(cursor, "c.product_id", "c.card_condition")
        cursor.execute(f"""
            SELECT
                c.quantity,
                c.price_paid,
                c.card_condition,
                {value_cols}
            FROM collection c
            {value_joins}
            WHERE c.user_id = %s
        """, (current_user.id,))
        collection_items = cursor.fetchall()

        nullable = paid_nullable(cursor)
        total_paid = 0
        total_value = 0
        pnl_value = 0
        pnl_paid = 0
        unpriced = 0
        no_price = 0
        for item in collection_items:
            value_item(item, honest)  # its own condition's price, Near Mint fallback, or none
            qty = item["quantity"] or 1
            paid = known_paid(item["price_paid"], nullable)
            current = item["current_price"]
            if paid is None:
                unpriced += 1  # unknown cost: in the binder's worth, not in P&L
            else:
                total_paid += paid * qty
            if current is None:
                no_price += 1  # no honest price now: not in the worth or the P&L
                continue
            total_value += current * qty
            if paid is not None:
                pnl_paid += paid * qty
                pnl_value += current * qty

        unrealized_pnl = pnl_value - pnl_paid

        cursor.execute("""
            SELECT 
                s.sale_price,
                (SELECT price_paid FROM collection 
                 WHERE product_id = s.product_id 
                 ORDER BY date_added DESC LIMIT 1) AS price_paid
            FROM sold s
            WHERE s.user_id = %s
        """, (current_user.id,))
        sold_items = cursor.fetchall()

        total_sold = sum(float(s["sale_price"] or 0) for s in sold_items)
        realized_pnl = 0

        cursor.execute("""
            SELECT p.id AS product_id, p.poketrace_id, p.name, p.set_name, p.image_url,
                   (SELECT price FROM price_history 
                    WHERE product_id = p.id 
                    ORDER BY recorded_at DESC LIMIT 1) AS current_price,
                   (SELECT price FROM price_history 
                    WHERE product_id = p.id 
                    ORDER BY recorded_at ASC LIMIT 1) AS first_price
            FROM products p
            WHERE p.user_id = %s
        """, (current_user.id,))
        trend_items = cursor.fetchall()

        biggest_gainer = None
        biggest_loser = None
        best_pct = -9999
        worst_pct = 9999

        for item in trend_items:
            current = float(item["current_price"] or 0)
            first = float(item["first_price"] or 0)
            if first > 0 and current > 0:
                pct = ((current - first) / first) * 100
                if pct > best_pct:
                    best_pct = pct
                    biggest_gainer = {
                        "name": item["name"],
                        "poketrace_id": item["poketrace_id"],
                        "product_id": item["product_id"],
                        "set_name": item["set_name"],
                        "image_url": item["image_url"],
                        "change_pct": round(pct, 2),
                        "current_price": current
                    }
                if pct < worst_pct:
                    worst_pct = pct
                    biggest_loser = {
                        "name": item["name"],
                        "poketrace_id": item["poketrace_id"],
                        "product_id": item["product_id"],
                        "set_name": item["set_name"],
                        "image_url": item["image_url"],
                        "change_pct": round(pct, 2),
                        "current_price": current
                    }

        cursor.close()
        conn.close()

        return {
            "binder_worth": round(total_value, 2),
            "total_paid": round(total_paid, 2),
            "unrealized_pnl": round(unrealized_pnl, 2),
            "total_sold": round(total_sold, 2),
            "realized_pnl": round(realized_pnl, 2),
            "total_pnl": round(unrealized_pnl + realized_pnl, 2),
            "unpriced_count": unpriced,
            "no_price_count": no_price,
            "biggest_gainer": biggest_gainer,
            "biggest_loser": biggest_loser
        }
    except Exception:
        return {"error": server_error("portfolio")}


SCAN_MAX_PIXELS = 50_000_000                   # ~50 megapixels; bigger is a "decompression bomb" risk


def scan_lookup(ids):
    """Cards from market_cards by id, in the same shape as search results (for the scanner's image match)."""
    ids = [i for i in ids if valid_poketrace_id(i)][:50]
    if not ids:
        return []
    conn = mysql.connector.connect(**db_config)
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT poketrace_id, name, set_name, set_slug, card_number, rarity, image_url, avg FROM market_cards "
                       "WHERE poketrace_id IN (" + ", ".join(["%s"] * len(ids)) + ")", ids)
        return [{"poketrace_id": r["poketrace_id"], "name": r["name"], "set_name": r["set_name"], "set_slug": r["set_slug"],
                 "number": r["card_number"], "rarity": r["rarity"], "image": r["image_url"],
                 "display_price": float(r["avg"]) if r["avg"] is not None else None} for r in cursor.fetchall()]
    finally:
        conn.close()


scan_history.init_app(app, db_config)   # scan history: logs each scan, owner-only "Recent scans" (see scan_history.py)


@app.route("/scan-card", methods=["POST"])
@login_required
@limiter.limit("10 per minute;100 per day", key_func=lambda: f"scan:{current_user.get_id()}")
def scan_card():
    from flask import request
    from PIL import ImageFilter, ImageOps, ImageEnhance

    if "image" not in request.files:
        return {"error": "No image uploaded"}, 400

    file = request.files["image"]

    try:
        # safe_image.open_photo reads only the header: it parses accepted formats only and checks the size before any pixels are decoded
        try:
            image = safe_image.open_photo(file.read(), SCAN_MAX_PIXELS)
        except safe_image.BadPhoto as bad:
            if bad.kind == "size":
                return {"error": "That photo is too large. Please use a smaller one."}, 400
            return {"error": "Please upload a JPG, PNG or WebP photo"}, 400

        if image.mode != "RGB":
            image = image.convert("RGB")

        # The reading rules (normal card or graded slab label) live in scanner_ocr.py. It searches our own
        # PokeTrace data (the pokemontcg.io service this used to call is gone) through search_cards.
        # (the third argument lets it read real card names from market_cards to recognise a name in a busy photo)
        try:
            return scanner_ocr.scan_image(image, search_cards, lambda: mysql.connector.connect(**db_config), scan_lookup)
        except pytesseract.TesseractNotFoundError:
            app.logger.error("scan_card: the tesseract program was not found")
            return {"error": "Photo reading is not available right now. Please search by name instead."}
        except pytesseract.TesseractError:
            return {"error": "I couldn't read that photo. Try a brighter, flatter one, or search by name instead."}
    except Exception:
        return {"error": server_error("scan_card")}

# ============================================================
# PokeTrace routes
# ============================================================

# Public card pages ask PokeTrace for the same card again and again. Keep successful answers
# for 10 minutes (per gunicorn worker) so visitors can't burn through the API quota.
PT_CACHE = {}          # (path, params) -> (expires_at, data)
PT_CACHE_SECONDS = 600
PT_CACHE_MAX = 2000
PT_REMAINING = {"value": None}  # PokeTrace requests left today, from its last reply (per worker)


POKETRACE_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def valid_poketrace_id(poketrace_id):
    """PokeTrace ids are UUIDs. Anything else (like an encoded ../) must never reach their API."""
    return bool(POKETRACE_ID.fullmatch(poketrace_id or ""))


PT_PAUSED = 429                 # what poketrace_get answers (without calling PokeTrace) when today's requests are being kept in reserve
PAUSED_MESSAGE = "Live prices are resting for today. Please try again tomorrow."
ANON_DAILY_PT = 3000            # per address and day, for logged-out visitors (an address can be a whole venue; the reserves are the real protection)
MEMBER_DAILY_PT = 3000


def pt_spending_paused():
    """True when a live PokeTrace call should not be made now (see pt_budget.py). Only inside a web request; jobs are never blocked here."""
    try:
        if not has_request_context():
            return False
        return pt_budget.blocked(bool(current_user.is_authenticated))
    except Exception:
        return False


def pt_daily_cap():
    """The daily cap for the routes that can spend PokeTrace requests: 3000 per ACCOUNT when logged in, 3000 per address for visitors."""
    return f"{MEMBER_DAILY_PT if current_user.is_authenticated else ANON_DAILY_PT} per day"


def poketrace_get(path, params=None, timeout=15):
    """GET https://api.poketrace.com/v1{path}. Returns (status_code, json or None)."""
    key = (path, tuple(sorted((params or {}).items())))
    hit = PT_CACHE.get(key)
    if hit and hit[0] > time.time():
        return 200, hit[1]
    if pt_spending_paused():
        return PT_PAUSED, None
    r = requests.get(f"https://api.poketrace.com/v1{path}",
                     headers={"X-API-Key": os.getenv("POKETRACE_API_KEY")}, params=params, timeout=timeout)
    pt_alert.note(r)
    pt_budget.record(r)
    remaining = r.headers.get("x-ratelimit-remaining")
    if remaining and remaining.isdigit():
        PT_REMAINING["value"] = int(remaining)  # what PokeTrace says is left today (see card_prices)
    if r.status_code != 200:
        return r.status_code, None
    data = r.json()
    if len(PT_CACHE) >= PT_CACHE_MAX:
        PT_CACHE.pop(next(iter(PT_CACHE)))  # drop the oldest entry
    PT_CACHE[key] = (time.time() + PT_CACHE_SECONDS, data)
    return 200, data


# ---- Card search ----
# People type things like "absol ex", "absol magma", "charizard 4/102" or just "96/95". PokeTrace's search
# matches card names, and names often lack "ex" (Absol 96/95 is just "Absol"), so:
#   - "ex" / "EX" / "-EX" is optional: it's dropped from the PokeTrace query, and ex cards rank first
#   - words that match a set name in our tracked_sets ("magma") pick the set: PokeTrace's own set filter
#   - a card number ("96/95", "XY62") narrows the results; a number alone is looked up in market_cards
#   - more than 20 results: PokeTrace's page cursor is passed back as next_cursor ("Load more")
# PokeTrace cost: 1 request per search or "Load more"; up to 3 when set words match 2-3 sets; 0 for a bare number.
SEARCH_LIMIT = 20
SEARCH_MAX_SETS = 3
NUMBER_RE = re.compile(r"^(?:[a-z]{0,5}\d{1,4}[a-z]?/[a-z]{0,5}\d{1,4}|[a-z]{1,5}\d{1,4})$")
_SETS_CACHE = {"at": 0, "sets": []}


def parse_search(query):
    """Split what someone typed into name words, an optional card number, and whether they said "ex"."""
    words, number, wants_ex = [], None, False
    for token in query.lower().replace(",", " ").split():
        token = token.strip(".")
        if token in ("ex", "-ex"):
            wants_ex = True
            continue
        if token.endswith("-ex"):          # "Absol-EX"
            wants_ex, token = True, token[:-3]
        if NUMBER_RE.match(token) and any(ch.isdigit() for ch in token):
            number = token
            continue
        if token:
            words.append(token)
    return words, number, wants_ex


def same_number(a, b):
    """'096/095' matches '96/95'; '96' matches '96/95'; promo numbers compare as text."""
    def parts(n):
        return [p.lstrip("0") or "0" for p in (n or "").lower().split("/")]
    pa, pb = parts(a), parts(b)
    return pa == pb or (len(pa) == 1 and pa[0] == pb[0])


def tracked_set_names():
    """[(slug, lowercased name)] of active sets, cached for an hour."""
    if time.time() - _SETS_CACHE["at"] > 3600:
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()
        cursor.execute("SELECT slug, name FROM tracked_sets WHERE active = 1")
        _SETS_CACHE["sets"] = [(slug, (name or "").lower()) for slug, name in cursor.fetchall()]
        cursor.close()
        conn.close()
        _SETS_CACHE["at"] = time.time()
    return _SETS_CACHE["sets"]


def pick_sets(words):
    """The first word is the card's name. Later words that appear in set names choose the set(s).
    Returns (name_words, set_slugs): set_slugs is empty when no set fits or too many do."""
    if len(words) < 2:
        return words, []
    sets = tracked_set_names()
    set_words = [w for w in words[1:] if len(w) >= 3 and any(w in name for _, name in sets)]
    if not set_words:
        return words, []
    matches = [slug for slug, name in sets if all(w in name for w in set_words)]
    if not 1 <= len(matches) <= SEARCH_MAX_SETS:
        return words, []
    return [w for w in words if w not in set_words], matches


def card_rows(cards):
    """PokeTrace cards -> our search result rows (TCGplayer NM price as the display price)."""
    rows = []
    for card in cards:
        tcg = ((card.get("prices") or {}).get("tcgplayer") or {})
        display_price = (tcg.get("NEAR_MINT") or {}).get("avg")
        if display_price is None:
            display_price = next((c.get("avg") for c in tcg.values() if c and c.get("avg")), None)
        rows.append({
            "poketrace_id": card.get("id"),
            "name": card.get("name"),
            "set_name": (card.get("set") or {}).get("name"),
            "set_slug": (card.get("set") or {}).get("slug"),
            "number": card.get("cardNumber"),
            "rarity": card.get("rarity"),
            "image": card.get("image"),
            "display_price": display_price,
        })
    return rows


def dedupe(rows):
    """PokeTrace sometimes has two records for one physical card (same set + number + name + rarity),
    one with a price and one without. Keep one, preferring the priced one."""
    kept = {}
    for r in rows:
        key = (r["set_slug"], r["number"], r["name"], r["rarity"])
        if key not in kept or (kept[key]["display_price"] is None and r["display_price"] is not None):
            kept[key] = r
    return list(kept.values())


def local_number_search(number, words):
    """A card number with little else: look it up in market_cards (no PokeTrace request)."""
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    # PokeTrace writes some numbers with leading zeros ("033/167"), some without ("96/95"): try the forms
    # people type, without zeros, and padded to 3 digits; same_number() below does the exact check
    parts = [p.lstrip("0") or "0" for p in number.split("/")]
    forms = {number, "/".join(parts), "/".join(p.zfill(3) if p.isdigit() else p for p in parts)}
    sql = """SELECT poketrace_id, name, set_name, set_slug, card_number, rarity, image_url, avg
             FROM market_cards WHERE (card_number IN (""" + ", ".join(["%s"] * len(forms)) + """)"""
    params = list(forms)
    if "/" not in number:  # "96" alone: any card numbered 96/...
        sql += " OR card_number LIKE %s OR card_number LIKE %s"
        params += [parts[0] + "/%", parts[0].zfill(3) + "/%"]
    sql += ")"
    for w in words:
        sql += " AND (LOWER(name) LIKE %s OR LOWER(set_name) LIKE %s)"
        params += [f"%{w}%", f"%{w}%"]
    cursor.execute(sql + " ORDER BY avg DESC LIMIT %s", params + [SEARCH_LIMIT])
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return [{"poketrace_id": r["poketrace_id"], "name": r["name"], "set_name": r["set_name"], "set_slug": r["set_slug"],
             "number": r["card_number"], "rarity": r["rarity"], "image": r["image_url"],
             "display_price": float(r["avg"]) if r["avg"] is not None else None}
            for r in rows if same_number(number, r["card_number"])]


@app.route("/poketrace-search/<path:query>")  # path: card numbers contain "/" (96/95)
@limiter.limit("60 per minute")
@shared_limiter.limit(lambda: pt_daily_cap(), key_func=visitor_key, scope="pt-spend")
def poketrace_search(query):
    """Search cards: name words, set words, card number, optional "ex". Query: ?cursor=<from next_cursor>."""
    return search_cards(query, (request.args.get("cursor") or "")[:200] or None)


def search_cards(query, cursor=None):
    """The search itself (also used by the scanner). Returns what a route returns: a dict, or (dict, status)."""
    if not os.getenv("POKETRACE_API_KEY"):
        return {"error": "PokeTrace API key not configured"}, 500
    query = query.strip()[:100]
    words, number, wants_ex = parse_search(query)
    try:
        if not words and number:
            results = local_number_search(number, [])
            return {"results": results, "total": len(results), "next_cursor": None,
                    "hint": None if results else "Add the card's name too, e.g. \"absol 96/95\"."}
        if not words:
            return {"results": [], "total": 0, "next_cursor": None}

        name_words, set_slugs = pick_sets(words)
        searches = [{"set": slug} for slug in set_slugs] or [{}]
        cards, next_cursor = [], None
        for extra in searches:
            params = {"search": " ".join(name_words), "market": "US", "limit": SEARCH_LIMIT, **extra}
            if cursor and len(searches) == 1:
                params["cursor"] = cursor
            status, body = poketrace_get("/cards", params, timeout=10)
            if status == PT_PAUSED:
                return {"error": PAUSED_MESSAGE}, 503
            if status != 200 or not body:
                return {"error": f"PokeTrace returned {status}"}, 502
            cards += body.get("data", []) or []
            pagination = body.get("pagination") or {}
            if len(searches) == 1 and pagination.get("hasMore"):
                next_cursor = pagination.get("nextCursor")

        results = dedupe(card_rows(cards))
        if set_slugs:
            # Whatever PokeTrace does with search + set together, keep only real matches: the chosen set(s)
            # and every name word in the card's name. Nothing left? One plain name search, same filter,
            # and if that's empty too, the plain name results (better than nothing).
            wanted = lambda r: r["set_slug"] in set_slugs and all(w in (r["name"] or "").lower() for w in name_words)
            in_set = [r for r in results if wanted(r)]
            if not in_set and not cursor:
                status, body = poketrace_get("/cards", {"search": " ".join(name_words), "market": "US",
                                                        "limit": SEARCH_LIMIT}, timeout=10)
                plain = dedupe(card_rows((body or {}).get("data", []) or [])) if status == 200 else []
                in_set = [r for r in plain if wanted(r)] or plain
                next_cursor = None
            results = in_set
        if number:
            results = [r for r in results if same_number(number, r["number"])]
            next_cursor = None  # paging would only continue the name search; the number already narrowed it
            if not results and not cursor:
                results = local_number_search(number, words)
        if wants_ex:  # cards that really are "ex" first, the rest (like "Absol" 96/95) after
            results.sort(key=lambda r: 0 if re.search(r"(^|[\s-])ex\b", (r["name"] or "").lower()) else 1)
        return {"results": results, "total": len(results), "next_cursor": next_cursor,
                "searched": {"name": " ".join(name_words), "sets": set_slugs, "number": number}}
    except Exception:
        return {"error": server_error("poketrace_search")}, 500


@app.route("/public-card/<path:poketrace_id>")
@limiter.limit("30 per minute")
@shared_limiter.limit(lambda: pt_daily_cap(), key_func=visitor_key, scope="pt-spend")
def public_card(poketrace_id):
    """View any card's price + history straight from PokeTrace. No login needed.
    Logged-out visitors get only the last 30 days of history."""
    if not valid_poketrace_id(poketrace_id):
        return {"error": "Card not found"}, 404
    POKETRACE_API_KEY = os.getenv("POKETRACE_API_KEY")
    if not POKETRACE_API_KEY:
        return {"error": "PokeTrace API key not configured"}, 500

    try:
        from datetime import datetime, timedelta

        status, detail = poketrace_get(f"/cards/{poketrace_id}", timeout=10)
        if status == PT_PAUSED:
            return {"error": PAUSED_MESSAGE}, 503
        if status != 200:
            return {"error": f"PokeTrace returned {status}"}, 500
        card = detail.get("data")
        if not card:
            return {"error": "Card not found"}, 404

        name = card.get("name", "Unknown")
        set_name = (card.get("set") or {}).get("name", "Unknown")
        image_url = card.get("image") or ""
        prices = card.get("prices", {}) or {}
        nm = (prices.get("tcgplayer", {}) or {}).get("NEAR_MINT") or {}
        current_price = nm.get("avg")

        h_status, h_data = poketrace_get(f"/cards/{poketrace_id}/prices/NEAR_MINT/history",
                                         params={"period": "all", "limit": 365})
        history = []
        if h_status == 200:
            raw = h_data.get("data", []) or []
            tcg_only = {}
            for point in raw:
                if point.get("source") != "tcgplayer":
                    continue
                date_str = point.get("date")
                price_val = point.get("median7d") or point.get("avg") or point.get("low") or point.get("high")
                if date_str and price_val is not None:
                    tcg_only[date_str] = {"price": float(price_val), "recorded_at": date_str + "T00:00:00"}
            history = sorted(tcg_only.values(), key=lambda x: x["recorded_at"])

        if not current_user.is_authenticated:
            cutoff = (datetime.now() - timedelta(days=30)).isoformat()
            history = [pt for pt in history if pt["recorded_at"] >= cutoff]

        return {
            "poketrace_id": poketrace_id,
            "name": name,
            "set_name": set_name,
            "image_url": image_url,
            "current_price": current_price,
            "history": history,
            "is_limited": not current_user.is_authenticated,
        }
    except Exception:
        return {"error": server_error("public_card")}, 500


def save_condition_rows(cursor, product_id, poketrace_id, card, nm_history):
    """Store this saved card's honest condition prices (migration 001), with 0 extra PokeTrace requests:
    all 5 conditions if the card page fetched them in the last 6 hours, otherwise Near Mint from the
    history the save just fetched (nm_history None = that request failed: store nothing)."""
    if not table_exists(cursor, "product_condition_prices"):
        return 0
    cached = read_price_cache(poketrace_id)
    if cached and cached.get("counts_available"):
        return store_condition_rows(cursor, product_id, cached["conditions"], CONDITION_KEYS)
    if nm_history is None:
        return 0
    from datetime import datetime, timezone
    summary = condition_summary(card, {"NEAR_MINT": nm_history}, datetime.now(timezone.utc).date())
    return store_condition_rows(cursor, product_id, summary, ["NEAR_MINT"])


@app.route("/save-card-poketrace/<path:poketrace_id>", methods=["GET", "POST"])
@login_required
def save_card_poketrace(poketrace_id):
    """Save a card using its PokeTrace ID. Pulls card detail + full price history.
    It changes data, so the pages call it with POST. GET still works ONLY for a page that was already open before this change (it sends Sec-Fetch-Site:
    same-origin or same-site); a link clicked on another site arrives as cross-site (or with no such header at all) and is refused, so nobody can be tricked
    into saving a card by a link."""
    if request.method == "GET" and request.headers.get("Sec-Fetch-Site") not in ("same-origin", "same-site"):
        return {"error": "Save cards from the site itself."}, 405
    if not valid_poketrace_id(poketrace_id):
        return {"error": "Card not found"}, 404
    if pt_spending_paused():
        return {"error": PAUSED_MESSAGE}, 503
    # ?watchlist=0 means track the card but keep it off the watchlist (used by trades)
    on_watchlist = 0 if request.args.get("watchlist") == "0" else 1
    POKETRACE_API_KEY = os.getenv("POKETRACE_API_KEY")
    if not POKETRACE_API_KEY:
        return {"error": "PokeTrace API key not configured"}, 500
    
    try:
        import json as json_mod
        headers = {"X-API-Key": POKETRACE_API_KEY}
        
        # 1. Fetch card detail
        detail_url = f"https://api.poketrace.com/v1/cards/{poketrace_id}"
        r = requests.get(detail_url, headers=headers, timeout=10)
        pt_alert.note(r)
        pt_budget.record(r)
        if r.status_code != 200:
            return {"error": f"PokeTrace card lookup returned {r.status_code}"}, 500
        
        card = r.json().get("data")
        if not card:
            return {"error": "Card not found"}, 404
        
        name = card.get("name", "Unknown")
        set_name = (card.get("set") or {}).get("name", "Unknown")
        card_number = card.get("cardNumber") or ""
        image_url = card.get("image") or ""
        
        # Pull current price from tcgplayer NEAR_MINT (configurable later)
        prices = card.get("prices", {}) or {}
        tcg_prices = prices.get("tcgplayer", {}) or {}
        nm = tcg_prices.get("NEAR_MINT") or {}
        current_price = nm.get("avg")
        
        # Build stats from the card detail
        stats = {
            "tcgplayer_NM_avg1d": nm.get("avg1d"),
            "tcgplayer_NM_avg7d": nm.get("avg7d"),
            "tcgplayer_NM_avg30d": nm.get("avg30d"),
            "tcgplayer_NM_saleCount": nm.get("saleCount"),
            "topPrice": card.get("topPrice"),
            "totalSaleCount": card.get("totalSaleCount"),
            "hasGraded": card.get("hasGraded"),
            "lastUpdated": card.get("lastUpdated"),
            "tier": "NEAR_MINT",
            "source": "tcgplayer",
        }
        
        # 2. Fetch FULL price history (period=all, limit=365)
        hist_url = f"https://api.poketrace.com/v1/cards/{poketrace_id}/prices/NEAR_MINT/history"
        h = requests.get(hist_url, headers=headers, params={"period": "all", "limit": 365}, timeout=15)
        pt_alert.note(h)
        pt_budget.record(h)
        history_points = []
        nm_history = None  # None = the history request failed (not the same as "no sales")
        if h.status_code == 200:
            history_points = h.json().get("data", []) or []
            nm_history = history_points
            print(f"[POKETRACE SAVE] {name}: fetched {len(history_points)} history points")
        else:
            print(f"[POKETRACE SAVE] {name}: history fetch returned {h.status_code}")
        
       # 3. Save to database
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor()

        # If this user already has this exact card, reuse it (no duplicate).
        # Refresh its history/stats/price instead of inserting a new row.
        cursor.execute(
            "SELECT id FROM products WHERE user_id = %s AND poketrace_id = %s LIMIT 1",
            (current_user.id, poketrace_id)
        )
        existing = cursor.fetchone()
        if existing:
            product_id = existing[0]
            cursor.execute(
                "UPDATE products SET poketrace_history = %s, poketrace_stats = %s, image_url = %s WHERE id = %s",
                (json_mod.dumps(history_points), json_mod.dumps(stats), image_url, product_id)
            )
            if on_watchlist:
                # A card saved earlier for the collection or a trade (watchlist=0) joins the watchlist now.
                # (watchlist=0 never takes a card OFF the watchlist.)
                cursor.execute("UPDATE products SET on_watchlist = 1 WHERE id = %s", (product_id,))
            if current_price:
                cursor.execute(
                    "INSERT INTO price_history (product_id, price) VALUES (%s, %s)",
                    (product_id, current_price)
                )
            save_condition_rows(cursor, product_id, poketrace_id, card, nm_history)
            conn.commit()
            cursor.close()
            conn.close()
            return {
                "success": True,
                "product_id": product_id,
                "name": name,
                "set_name": set_name,
                "card_number": card_number,
                "price": current_price,
                "history_points": len(history_points),
                "image_url": image_url,
                "already_existed": True,
            }

        cursor.execute(
            """INSERT INTO products
            (user_id, on_watchlist, name, type, set_name, card_number, poketrace_id, poketrace_history, poketrace_stats, image_url)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (current_user.id, on_watchlist, name, "card", set_name, card_number, poketrace_id,
             json_mod.dumps(history_points), json_mod.dumps(stats), image_url)
        )
        product_id = cursor.lastrowid
        
        # Seed local price_history table with current price (keeps legacy code working)
        if current_price:
            cursor.execute(
                "INSERT INTO price_history (product_id, price) VALUES (%s, %s)",
                (product_id, current_price)
            )
        
        save_condition_rows(cursor, product_id, poketrace_id, card, nm_history)
        conn.commit()
        cursor.close()
        conn.close()
        
        return {
            "success": True,
            "product_id": product_id,
            "name": name,
            "set_name": set_name,
            "card_number": card_number,
            "price": current_price,
            "history_points": len(history_points),
            "image_url": image_url,
        }
    except Exception:
        return {"error": server_error("save_card_poketrace")}, 500
# ============================================================
# Authentication routes
# ============================================================

# Open signup (no invite code since 2026-10-24). Bots are slowed by the per-IP limit below and
# caught by a honeypot: a "website" field that people never see, so only a bot fills it in.
USERNAME_OK = re.compile(r"[A-Za-z0-9._-]+")
USERNAME_MAX = 30
PASSWORD_MAX_BYTES = 72  # bcrypt only uses the first 72 bytes, and bcrypt 5 refuses anything longer


def password_too_long(password):
    return len(password.encode("utf-8")) > PASSWORD_MAX_BYTES


def new_password_problem(password, username=None, email=None):
    """The password rules for a NEW password (signup, change password, reset). -> an error message, or None when it is fine.
    username / email: the account it is for, so a password equal to either is refused. Logging in is never checked against these."""
    if len(password) < 8:
        return "Password must be at least 8 characters"
    if password_too_long(password):
        return "Password is too long (72 characters at most)"
    return password_rules.problem(password, username, email)


login_emails.init_app(app, db_config, limiter)   # confirm link routes (login_emails.py); nothing is sent until RESEND_API_KEY is set
password_reset.init_app(app, db_config, shared_limiter, new_password_problem)   # "Forgot password?" by email (password_reset.py); off until RESEND_API_KEY is set


@app.route("/signup", methods=["POST"])
@shared_limiter.limit("3 per hour")
def signup():
    data = json_input.body()
    username = json_input.text(data, "username", strip=True)
    email = json_input.text(data, "email", strip=True).lower()
    password = json_input.text(data, "password")

    # Honeypot: a real person can't see or tab to this field. Answer like any failed signup, without
    # saying why, so a bot learns nothing; log it so we can see how often it happens.
    if json_input.text(data, "website", strip=True):
        app.logger.warning("signup honeypot filled")
        return {"error": "Signup failed. Please try again."}, 400

    # Validate inputs
    if not username or not email or not password:
        return {"error": "All fields are required"}, 400
    if len(username) < 3 or len(username) > USERNAME_MAX:
        return {"error": f"Username must be 3 to {USERNAME_MAX} characters"}, 400
    if "@" in username:
        # Login accepts a username or an email, so a new username may not look like an email address (older accounts that do keep working)
        return {"error": "Usernames can't contain @. Your email address is for logging in too."}, 400
    if not USERNAME_OK.fullmatch(username):
        # New names only: nothing that can pass for another name (spaces, hidden characters, other alphabets). Older names keep working.
        return {"error": "Usernames can use letters a to z, numbers, dots, dashes and underscores."}, 400
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 254:
        return {"error": "Enter a valid email address"}, 400
    problem = new_password_problem(password, username, email)
    if problem:
        return {"error": problem}, 400

    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        # Check username/email not taken
        cursor.execute("SELECT id FROM users WHERE username = %s OR email = %s", (username, email))
        if cursor.fetchone():
            return {"error": "Username or email already in use"}, 400

        # Hash password and create user
        pw_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        try:
            cursor.execute(
                "INSERT INTO users (username, email, password_hash) VALUES (%s, %s, %s)",
                (username, email, pw_hash)
            )
        except mysql.connector.IntegrityError:
            # Two signups with the same name at the same moment: the second one lands here
            conn.rollback()
            return {"error": "Username or email already in use"}, 400
        new_user_id = cursor.lastrowid
        conn.commit()

        # Log them in immediately
        user = User(new_user_id, username, email)
        session.permanent = True  # 30-day login (see PERMANENT_SESSION_LIFETIME)
        login_user(user)
        login_emails.after_login(app, new_user_id, email, signup=True)   # remembers this device silently (never raises)
        login_emails.welcome(new_user_id, email)                        # the confirm email, in the background, only when a key is set
        return {"success": True, "user": {"id": new_user_id, "username": username, "email": email}}
    except Exception:
        conn.rollback()
        return {"error": server_error("signup")}, 500
    finally:
        cursor.close()
        conn.close()


def find_login_row(cursor, ident):
    """The account a login box entry means: an exact username wins; only when there is no such username is it tried as an email
    (outside spaces and upper/lower case ignored). users.username and users.email are utf8mb4_0900_ai_ci and UNIQUE, so two accounts can never
    share a name or an email in different case; an accent-insensitive database match is re-checked letter for letter on the email."""
    cursor.execute("SELECT id, username, email, password_hash FROM users WHERE username = %s", (ident,))
    row = cursor.fetchone()
    if row:
        return row
    if "@" in ident:
        wanted = ident.strip().lower()
        cursor.execute("SELECT id, username, email, password_hash FROM users WHERE email = %s", (wanted,))
        row = cursor.fetchone()
        if row and (row["email"] or "").strip().lower() == wanted:
            return row
    return None


_DUMMY_HASH = []


def dummy_password_hash():
    """A real bcrypt hash (same cost as real accounts) that no password matches: checked when the name or email is unknown, so an unknown
    entry takes as long as a wrong password and nobody can tell which names or emails have accounts. Made once, on first use."""
    if not _DUMMY_HASH:
        _DUMMY_HASH.append(bcrypt.hashpw(secrets.token_bytes(24), bcrypt.gensalt()))
    return _DUMMY_HASH[0]


def login_account_key():
    """Failed-login limit key: one per ACCOUNT, so trying the username and then the email does not give twice the guesses.
    An entry that is no account keeps its own key. Worked out once per request."""
    if "login_key" not in g:
        data = json_input.body()
        ident = json_input.text(data, "username", strip=True)
        key = "login-user:" + ident.lower()
        try:
            conn = mysql.connector.connect(**db_config)
            try:
                cur = conn.cursor(dictionary=True)
                row = find_login_row(cur, ident) if ident else None
                cur.close()
            finally:
                conn.close()
            if row:
                key = f"login-acct:{row['id']}"
        except Exception:
            pass                                    # database trouble: fall back to the name itself (the old behaviour)
        g.login_key = key
    return g.login_key


@app.route("/login", methods=["POST"])
@shared_limiter.limit("5 per minute")
# Per-username cap that only counts failed logins, so one account can't be guessed slowly from many IPs
@shared_limiter.limit("10 per 15 minutes", key_func=login_account_key, deduct_when=lambda r: r.status_code == 401)
def login():
    data = json_input.body()
    username = json_input.text(data, "username", strip=True)
    password = json_input.text(data, "password")

    if not username or not password:
        return {"error": "Username and password required"}, 400
    if password_too_long(password):
        # No real password is this long (signup refuses them), and bcrypt 5 would crash on it
        return {"error": "Invalid username or password"}, 401

    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        row = find_login_row(cursor, username)
        # One bcrypt check in EVERY case (a made-up hash when there is no such account), so the answer, the status and the time
        # are the same for a wrong name, a wrong email and a wrong password
        stored = row["password_hash"].encode("utf-8") if row else dummy_password_hash()
        matched = bcrypt.checkpw(password.encode("utf-8"), stored)
        if not row or not matched:
            app.logger.warning("login failed")  # counted by agents/ops_report.py; no username logged
            return {"error": "Invalid username or password"}, 401

        user = User(row["id"], row["username"], row["email"])
        session.permanent = True  # 30-day login (see PERMANENT_SESSION_LIFETIME)
        login_user(user)
        session["epoch"] = session_epoch.epoch_of(cursor, row["id"])  # a later password reset signs this login out
        login_emails.after_login(app, row["id"], row["email"])        # remembers the device; a new one gets the "new login" email (never raises)
        return {"success": True, "user": {"id": row["id"], "username": row["username"], "email": row["email"]}}
    finally:
        cursor.close()
        conn.close()


def password_try_key():
    """Wrong-password tries inside Settings (change password, log out other devices) are counted per account, together."""
    return f"settings-password:{current_user.get_id()}"


def _checked_account(cursor, password):
    """The logged-in account's row (password_hash, username, email) when `password` is its password, else None."""
    cursor.execute("SELECT password_hash, username, email FROM users WHERE id = %s", (current_user.id,))
    row = cursor.fetchone()
    if not row or not password or password_too_long(password):
        return None
    if not bcrypt.checkpw(password.encode("utf-8"), row["password_hash"].encode("utf-8")):
        return None
    return row


def cancel_reset_links(cursor, user_id):
    """Unused "forgot password" links for this account stop working (called when the password changes or other devices are logged out), so a link
    that was emailed earlier can't be used afterwards. Does nothing before the password_resets table exists."""
    try:
        cursor.execute("UPDATE password_resets SET used_at = NOW() WHERE user_id = %s AND used_at IS NULL", (user_id,))
    except mysql.connector.Error:
        pass


@app.route("/change-password", methods=["POST"])
@login_required
@shared_limiter.limit("20 per hour")
@shared_limiter.limit("5 per 15 minutes", key_func=password_try_key, deduct_when=lambda r: r.status_code == 403)
def change_password():
    """Settings -> change password. Needs the current password; the new one follows the signup rules (and is not a very common one).
    Signs every OTHER device out (session epoch) and keeps this one, then sends "Your password was changed"."""
    data = json_input.body()
    current = json_input.text(data, "current_password")
    new = json_input.text(data, "new_password")
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        row = _checked_account(cursor, current)
        if not row:
            app.logger.warning("change-password: wrong password")
            return {"error": "Your current password isn't right."}, 403
        problem = new_password_problem(new, row["username"], row["email"])
        if problem:
            return {"error": problem}, 400
        if new == current:
            return {"error": "Choose a password you are not using now."}, 400
        pw_hash = bcrypt.hashpw(new.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        cursor.execute("UPDATE users SET password_hash = %s WHERE id = %s", (pw_hash, current_user.id))
        cancel_reset_links(cursor, current_user.id)
        session_epoch.bump(cursor, current_user.id)             # every other login stops working ...
        session["epoch"] = session_epoch.epoch_of(cursor, current_user.id)   # ... this one is kept
        conn.commit()
    except Exception:
        conn.rollback()
        return {"error": server_error("change_password")}, 500
    finally:
        cursor.close()
        conn.close()
    security_emails.password_changed(row["email"])
    return {"success": True}


@app.route("/logout-other-devices", methods=["POST"])
@login_required
@shared_limiter.limit("20 per hour")
@shared_limiter.limit("5 per 15 minutes", key_func=password_try_key, deduct_when=lambda r: r.status_code == 403)
def logout_other_devices():
    """Settings -> "Log out all other devices". Asks for the password, then ends every other login and keeps this one."""
    data = json_input.body()
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        if not _checked_account(cursor, json_input.text(data, "password")):
            app.logger.warning("logout-other-devices: wrong password")
            return {"error": "That password isn't right."}, 403
        cancel_reset_links(cursor, current_user.id)
        session_epoch.bump(cursor, current_user.id)
        session["epoch"] = session_epoch.epoch_of(cursor, current_user.id)
        conn.commit()
    except Exception:
        conn.rollback()
        return {"error": server_error("logout_other_devices")}, 500
    finally:
        cursor.close()
        conn.close()
    return {"success": True}


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    session.clear()  # nothing left in the session, so Flask deletes the cookie instead of re-sending it
    return {"success": True}


@app.route("/delete-account", methods=["POST"])
@login_required
@shared_limiter.limit("5 per hour")
def delete_account():
    """Delete the logged-in user and everything they own, then log them out.
    Needs the account password and the word DELETE, so a stolen session or a mis-click can't do it.
    One transaction: either everything is deleted or nothing is."""
    data = json_input.body()
    if json_input.text(data, "confirm", strip=True) != "DELETE":
        return {"error": "Type DELETE to confirm."}, 400
    password = json_input.text(data, "password")
    uid = current_user.id

    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT password_hash FROM users WHERE id = %s", (uid,))
        row = cursor.fetchone()
        if not row or not bcrypt.checkpw(password.encode("utf-8"), row["password_hash"].encode("utf-8")):
            app.logger.warning("delete-account: wrong password")
            return {"error": "That password isn't right."}, 403

        cursor.execute("SELECT table_name AS t FROM information_schema.tables WHERE table_schema = DATABASE()")
        tables = {r["t"] for r in cursor.fetchall()}
        my_products = "SELECT id FROM products WHERE user_id = %s"
        steps = [
            # shares: people who opened my links, links I opened, then my links
            ("share_access", "DELETE FROM share_access WHERE share_link_id IN (SELECT id FROM share_links WHERE owner_id = %s)"),
            ("share_access", "DELETE FROM share_access WHERE viewer_id = %s"),
            ("share_links", "DELETE FROM share_links WHERE owner_id = %s"),
            # trades: the cards in each trade, then the trades
            # trade offers to or from me (migration 014): open ones disappear for the other person too; nothing moves
            ("trade_offer_items", "DELETE FROM trade_offer_items WHERE offer_id IN (SELECT id FROM trade_offers WHERE from_user = %s OR to_user = %s)"),
            ("trade_offers", "DELETE FROM trade_offers WHERE from_user = %s OR to_user = %s"),
            ("trade_items", "DELETE FROM trade_items WHERE trade_id IN (SELECT id FROM trades WHERE user_id = %s)"),
            ("trades", "DELETE FROM trades WHERE user_id = %s"),
            # binder
            ("sold", "DELETE FROM sold WHERE user_id = %s"),
            ("collection", "DELETE FROM collection WHERE user_id = %s"),
            # watchlist cards and everything hanging off them
            ("alerts", f"DELETE FROM alerts WHERE product_id IN ({my_products})"),
            # email confirmation, remembered devices and the account-email log (migration 018)
            ("email_confirmations", "DELETE FROM email_confirmations WHERE user_id = %s"),
            ("known_devices", "DELETE FROM known_devices WHERE user_id = %s"),
            ("account_mail_log", "DELETE FROM account_mail_log WHERE user_id = %s"),
            # price alerts (feature/alerts): rules, delivery settings, linked Discord account, queued digests
            ("price_alerts", "DELETE FROM price_alerts WHERE user_id = %s"),
            ("alert_settings", "DELETE FROM alert_settings WHERE user_id = %s"),
            ("discord_links", "DELETE FROM discord_links WHERE user_id = %s"),
            ("alert_outbox", "DELETE FROM alert_outbox WHERE user_id = %s"),
            ("sealed_holdings", "DELETE FROM sealed_holdings WHERE user_id = %s"),   # sealed boxes (migration 013)
            ("grade_checks", "DELETE FROM grade_checks WHERE user_id = %s"),         # saved grade checks (migration 016)
            ("product_condition_prices", f"DELETE FROM product_condition_prices WHERE product_id IN ({my_products})"),
            ("price_history", f"DELETE FROM price_history WHERE product_id IN ({my_products})"),
            ("products", "DELETE FROM products WHERE user_id = %s"),
            # the account itself, with its last_seen time (a column on this row)
            ("users", "DELETE FROM users WHERE id = %s"),
        ]
        deleted = {}
        for table, sql in steps:
            if table not in tables:            # e.g. a table from a migration that hasn't run yet
                continue
            cursor.execute(sql, (uid,) * sql.count("%s"))
            deleted[table] = deleted.get(table, 0) + cursor.rowcount
        conn.commit()
        app.logger.warning("account deleted (%d rows)", sum(deleted.values()))   # no username in the log
        # Log out like /logout: an empty session makes Flask delete the 30-day cookie instead of re-sending it.
        # Other devices' cookies stop working too: load_user finds no row and treats them as logged out.
        logout_user()
        session.clear()
        return {"success": True, "deleted": deleted}
    except Exception:
        conn.rollback()
        return {"error": server_error("delete_account")}, 500
    finally:
        cursor.close()
        conn.close()


# ============================================================
# Trade logging routes
# ============================================================

def _chunks(seq, n):
    seq = list(seq)
    return [seq[i:i + n] for i in range(0, len(seq), n)]


def _latest_prices(cursor, product_ids):
    """{product_id: latest price (float)} for many cards: ONE query per 500 cards, and MySQL picks each card's newest row itself
    (it never sends a card's whole price history to Python). Same answer as _current_price for each card, ties included
    (two prices with the same time: the older row)."""
    out = {}
    hint = price_history_hint(cursor)
    for chunk in _chunks(sorted(product_ids), 500):
        cursor.execute(
            f"SELECT p.id AS product_id, (SELECT price FROM price_history{hint} WHERE product_id = p.id "
            f"ORDER BY recorded_at DESC, id ASC LIMIT 1) AS price FROM products p WHERE p.id IN ({','.join(['%s'] * len(chunk))})",
            tuple(chunk)
        )
        for row in cursor.fetchall():
            if row["price"] is not None:
                out[row["product_id"]] = float(row["price"])
    return out


def _current_price(cursor, product_id):
    """Get a card's latest price from price_history. Returns float or None."""
    if not product_id:
        return None
    cursor.execute(
        "SELECT price FROM price_history WHERE product_id = %s ORDER BY recorded_at DESC LIMIT 1",
        (product_id,)
    )
    row = cursor.fetchone()
    if row:
        # row may be a dict or tuple depending on cursor type
        return float(row["price"]) if isinstance(row, dict) else float(row[0])
    return None


class TradeInputError(Exception):
    """A trade request that is wrong in a way the person can fix (shown to them as is)."""


@app.route("/log-trade", methods=["POST"])
@login_required
def log_trade():
    data = json_input.body()
    from datetime import date

    trade_date = data.get("trade_date") or str(date.today())
    try:
        if not isinstance(trade_date, str):
            raise ValueError
        date.fromisoformat(trade_date)                       # a real calendar day, written 2026-12-01
    except ValueError:
        return {"success": False, "error": "Check the date: it must be a real day, like 2026-12-01."}, 400
    try:
        cash_amount = float(data.get("cash_amount") or 0)
    except (TypeError, ValueError):
        return {"success": False, "error": "Check the cash amount: it must be a number of 0 or more."}, 400
    if cash_amount > 1000000:
        return {"success": False, "error": "Check the cash amount: the most is $1,000,000."}, 400
    cash_direction = data.get("cash_direction") or "none"
    notes = json_input.text(data, "notes", strip=True)
    if len(notes) > 2000:
        return {"success": False, "error": "The notes are too long (the most is 2,000 characters)."}, 400

    gave_items = data.get("gave") or []
    got_items = data.get("got") or []

    if not isinstance(gave_items, list) or not isinstance(got_items, list):
        return {"success": False, "error": "Send the cards as lists."}, 400
    if not gave_items and not got_items:
        # one side may be empty (a gift, or a card sold for cash); no cards at all is not a trade
        return {"success": False, "error": "Add at least one card, on either side."}, 400
    if cash_direction not in ("none", "paid", "received") or cash_amount != cash_amount or cash_amount < 0 or cash_amount in (float("inf"),):
        return {"success": False, "error": "Check the cash amount: it must be a number of 0 or more."}, 400

    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    not_removed = []       # cards you gave that were not in your collection: nothing was taken out for them
    try:
        cursor.execute(
            """INSERT INTO trades
            (user_id, trade_date, cash_amount, cash_direction, notes)
            VALUES (%s, %s, %s, %s, %s)""",
            (current_user.id, trade_date, cash_amount, cash_direction, notes)
        )
        trade_id = cursor.lastrowid

        def parse_value(raw):
            """A blank agreed value stays NULL (unknown); a typed 0 stays 0."""
            if raw in (None, ""):
                return None
            val = float(raw)
            if val != val or val in (float("inf"), float("-inf")) or val < 0:
                raise ValueError("agreed value")
            return val

        def add_item(side, item):
            if not isinstance(item, dict):
                raise TradeInputError("Each card must be an object.")
            pid = item.get("product_id") or None
            if pid is not None:
                try:
                    pid = int(pid)
                except (TypeError, ValueError):
                    raise TradeInputError("That card is not one of your saved cards.")
                # a product id from the browser must be my saved card (the page saves a card first and sends the id that gives back)
                # mine (products.user_id) OR in my collection right now (old rows can have no owner); anything else is refused
                cursor.execute("SELECT p.id FROM products p WHERE p.id = %s AND (p.user_id = %s OR EXISTS "
                               "(SELECT 1 FROM collection c WHERE c.product_id = p.id AND c.user_id = %s))", (pid, current_user.id, current_user.id))
                if cursor.fetchone() is None:
                    raise TradeInputError("That card is not one of your saved cards. Pick it from the search again.")
            name = json_input.text(item, "name", strip=True)[:255]
            val = parse_value(item.get("agreed_value"))
            cursor.execute(
                "INSERT INTO trade_items (trade_id, side, product_id, card_name, agreed_value) VALUES (%s, %s, %s, %s, %s)",
                (trade_id, side, pid, name, val)
            )
            return pid, val

        for item in gave_items:
            pid, val = add_item("gave", item)
            if not pid:
                continue
            cid = item.get("collection_id")
            if cid not in (None, ""):
                # the owner picked this copy: it must be theirs and be this card
                try:
                    cid = int(cid)
                except (TypeError, ValueError):
                    conn.rollback()
                    return {"success": False, "error": "That copy is not in your collection."}, 400
                cursor.execute("SELECT id, quantity FROM collection WHERE id = %s AND user_id = %s AND product_id = %s",
                               (cid, current_user.id, pid))
                row = cursor.fetchone()
                if not row:
                    conn.rollback()
                    return {"success": False, "error": "That copy is not in your collection, so nothing was saved. Pick the copy again."}, 400
            else:
                cursor.execute("SELECT id, quantity FROM collection WHERE product_id = %s AND user_id = %s ORDER BY date_added ASC",
                               (pid, current_user.id))
                rows = cursor.fetchall()
                if len(rows) > 1:
                    # several copies and none picked: never guess which one leaves your collection
                    conn.rollback()
                    return {"success": False, "error": f"You own more than one copy of {(item.get('name') or 'a card').strip()}. Pick which copy you gave."}, 400
                row = rows[0] if rows else None
            if not row:
                not_removed.append(json_input.text(item, "name", strip=True) or "a card")
                continue
            if row["quantity"] and row["quantity"] > 1:
                cursor.execute("UPDATE collection SET quantity = quantity - 1 WHERE id = %s", (row["id"],))
            else:
                cursor.execute("DELETE FROM collection WHERE id = %s", (row["id"],))

        for item in got_items:
            pid, val = add_item("got", item)
            if pid:
                cursor.execute(
                    "SELECT id, quantity FROM collection WHERE product_id = %s AND user_id = %s LIMIT 1",
                    (pid, current_user.id)
                )
                row = cursor.fetchone()
                if row:
                    cursor.execute("UPDATE collection SET quantity = quantity + 1 WHERE id = %s", (row["id"],))
                else:
                    paid = val                                  # blank stays unknown (NULL), a typed 0 stays 0
                    if paid is None and not paid_nullable(cursor):
                        paid = 0                                # column can't hold "unknown" yet; 0 is read back as unknown
                    cursor.execute(
                        "INSERT INTO collection (user_id, product_id, quantity, price_paid, priority) VALUES (%s, %s, %s, %s, %s)",
                        (current_user.id, pid, 1, paid, "normal")
                    )

        conn.commit()
        return {"success": True, "trade_id": trade_id, "not_removed": not_removed}
    except TradeInputError as e:
        conn.rollback()
        return {"success": False, "error": str(e)}, 400
    except ValueError:
        conn.rollback()
        return {"success": False, "error": "Check the agreed values and the cash amount: they must be numbers."}, 400
    except Exception:
        conn.rollback()
        return {"success": False, "error": server_error("log_trade")}, 500
    finally:
        cursor.close()
        conn.close()


@app.route("/trades")
@login_required
def get_trades():
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(
            "SELECT * FROM trades WHERE user_id = %s ORDER BY trade_date DESC, id DESC",
            (current_user.id,)
        )
        trades = cursor.fetchall()
        # ONE query for every trade's cards and ONE for their latest prices (it used to be 1 + 3 per trade: 1,500 queries for 500 trades)
        items_by_trade = {}
        product_ids = set()
        for chunk in _chunks([t["id"] for t in trades], 500):
            cursor.execute(
                f"SELECT trade_id, side, product_id, card_name, agreed_value FROM trade_items WHERE trade_id IN ({','.join(['%s'] * len(chunk))}) ORDER BY id",
                tuple(chunk)
            )
            for it in cursor.fetchall():
                items_by_trade.setdefault(it["trade_id"], []).append(it)
                if it["product_id"]:
                    product_ids.add(it["product_id"])
        prices = _latest_prices(cursor, product_ids)
        result = []
        for t in trades:
            cash = float(t["cash_amount"] or 0)
            direction = t["cash_direction"] or "none"

            items = items_by_trade.get(t["id"], [])

            gave_cards = []
            got_cards = []
            gave_market_total = 0.0
            got_market_total = 0.0
            gave_has_price = False
            got_has_price = False

            for it in items:
                market = prices.get(it["product_id"]) if it["product_id"] else None
                agreed = float(it["agreed_value"]) if it["agreed_value"] is not None else None
                card = {
                    "name": it["card_name"],
                    "agreed": agreed,
                    "market_now": market,
                }
                if it["side"] == "gave":
                    gave_cards.append(card)
                    if market is not None:
                        gave_market_total += market
                        gave_has_price = True
                else:
                    got_cards.append(card)
                    if market is not None:
                        got_market_total += market
                        got_has_price = True

            net_now = None
            pct_now = None
            # an empty side counts as 0 (a gift, or a card sold for cash); a side WITH cards needs at least one price
            if (gave_has_price or not gave_cards) and (got_has_price or not got_cards):
                gave_total = gave_market_total + (cash if direction == "paid" else 0)
                got_total = got_market_total + (cash if direction == "received" else 0)
                net_now = round(got_total - gave_total, 2)
                if gave_total > 0:
                    pct_now = round((net_now / gave_total) * 100, 1)

            result.append({
                "id": t["id"],
                "trade_date": t["trade_date"].isoformat() if hasattr(t["trade_date"], "isoformat") else t["trade_date"],
                "accepted_at": utc_iso(t.get("accepted_at")),            # only trades made by accepting an offer have it (database change 015); a hand-logged trade keeps the date typed. trades.created_at is NEVER used for the day.
                "gave_cards": gave_cards,
                "got_cards": got_cards,
                "gave_market_total": round(gave_market_total, 2) if gave_has_price else None,
                "got_market_total": round(got_market_total, 2) if got_has_price else None,
                "cash_amount": cash,
                "cash_direction": direction,
                "notes": t["notes"],
                "net_now": net_now,
                "pct_now": pct_now,
            })

        return {"trades": result}
    except Exception:
        return {"error": server_error("get_trades")}, 500
    finally:
        cursor.close()
        conn.close()



@app.route("/delete-trade/<int:trade_id>", methods=["DELETE"])
@login_required
def delete_trade(trade_id):
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM trades WHERE id = %s AND user_id = %s", (trade_id, current_user.id))
        removed = cursor.rowcount
        conn.commit()
        if not removed:        # already deleted (another tab) or not yours
            return {"success": False, "error": "That trade is not in your list any more."}, 404
        return {"success": True}
    except Exception:
        return {"success": False, "error": server_error("delete_trade")}, 500
    finally:
        cursor.close()
        conn.close()
def email_flags(user_id):
    """For Settings: whether this account's email is confirmed (True/False, None before migration 018) and whether the site can send email at all.
    Cheap while 018 has not been run: login_emails.supported() asks the database at most every 30 seconds."""
    try:
        if not login_emails.supported():
            return None, False
        conn = mysql.connector.connect(**db_config)
        try:
            cur = conn.cursor()
            confirmed = login_emails.email_confirmed(cur, user_id)
            cur.close()
        finally:
            conn.close()
        return confirmed, login_emails.sending_available()
    except Exception:
        return None, False


@app.route("/me")
def me():
    if current_user.is_authenticated:
        confirmed, sending = email_flags(current_user.id)
        return {"user": {"id": current_user.id, "username": current_user.username, "email": current_user.email,
                         "email_confirmed": confirmed, "email_sending": sending,
                         "alerts_enabled": alert_routes.alerts_enabled(),
                         "condition_signs": signs_supported(),
                         "alerts_problem": alerts_problem(current_user.id) if alert_routes.alerts_enabled() else None}}
    return {"user": None}
# ============================================================
# Share link routes
# ============================================================

# create-share, my-shares, revoke-share, share-viewers and shared/<token> live in shares.py (limits, watchlist,
# guests, live view). They are switched on at the bottom of this file.

@app.route("/shared-with-me")
@login_required
def shared_with_me():
    """List everyone who has shared their collection with me (via links I've opened)."""
    from datetime import datetime, timezone
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT sl.token, sl.label, sl.expires_at, u.username AS owner_name
            FROM share_access sa
            JOIN share_links sl ON sa.share_link_id = sl.id
            JOIN users u ON sl.owner_id = u.id
            WHERE sa.viewer_id = %s AND sl.active = 1
            ORDER BY sa.first_opened DESC
        """, (current_user.id,))
        rows = cursor.fetchall()
        shares = []
        for r in rows:
            if r["expires_at"] is not None and r["expires_at"] < datetime.now(timezone.utc).replace(tzinfo=None):      # expires_at is stored in UTC
                continue
            shares.append({
                "token": r["token"],
                "owner_name": r["owner_name"],
                "label": r["label"],
                "expires_at": r["expires_at"].isoformat() + "Z" if r["expires_at"] else None,        # UTC: say so, or a browser reads it as local time
            })
        return {"shares": shares}
    except Exception:
        return {"error": server_error("shared_with_me")}, 500
    finally:
        cursor.close()
        conn.close()


# ============================================================
# Discovery — global market movers
# ============================================================

def table_exists(cursor, name):
    cursor.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = %s",
                   (name,))
    row = cursor.fetchone()
    return bool(row) and (row["n"] if isinstance(row, dict) else row[0]) > 0


def column_exists(cursor, table, column):
    cursor.execute("SELECT COUNT(*) AS n FROM information_schema.columns WHERE table_schema = DATABASE() "
                   "AND table_name = %s AND column_name = %s", (table, column))
    row = cursor.fetchone()
    return bool(row) and (row["n"] if isinstance(row, dict) else row[0]) > 0


# Price alerts (migration 003): every route lives in alerts/routes.py and stays switched off until
# ALERTS_ENABLED=true is in .env. alerts_problem() feeds the "Discord DMs are closed" banner via /me.
import alerts.routes as alert_routes  # noqa: E402
alerts_problem = alert_routes.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error,
                                       table_exists=table_exists)


# Movers and the set list skip market_cards rows the nightly sweep hasn't refreshed in this many days.
# A row stops being refreshed when PokeTrace renames its set (the sweep asks for the old name and the card
# isn't returned), and its prices then freeze while still looking current.
MARKET_FRESH_DAYS = 7
# The home page's set section. A slug here = show that set as "Featured set" (our pick, not a claim that it's
# the newest). "" = pick the newest dated English set instead (needs release dates from PokeTrace, which it
# doesn't send yet). Change this one line, then deploy.
FEATURED_SET = "me-30th-celebration-classic-collection"


@app.route("/market-sets")
@limiter.limit("120 per minute;5000 per day")
def market_sets():
    """Sets that have enough ranked cards to be worth filtering by."""
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT set_slug, MAX(set_name) AS set_name, COUNT(*) AS card_count
            FROM market_cards
            WHERE avg30d >= 10 AND sale_count >= 50 AND last_synced >= NOW() - INTERVAL %s DAY
            GROUP BY set_slug
            HAVING card_count >= 3
            ORDER BY set_name ASC
        """, (MARKET_FRESH_DAYS,))
        return {"sets": cursor.fetchall()}
    except Exception:
        return {"error": server_error("market_sets")}, 500
    finally:
        cursor.close()
        conn.close()


@app.route("/new-set")
@limiter.limit("120 per minute;5000 per day")
def new_set():
    """The home page's set section: its cards by price (high to low).
    FEATURED_SET set -> that set, labeled as our pick ("featured": true, no release date claimed).
    Otherwise the newest English set by PokeTrace's release date (tracked_sets.release_date, migration 005);
    English = none of its cards is a "(Japanese)" card. Nothing to show -> {"set": null, "reason": ...}."""
    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        if FEATURED_SET:
            cursor.execute("SELECT MAX(set_name) AS name FROM market_cards WHERE set_slug = %s", (FEATURED_SET,))
            row = cursor.fetchone()
            found = {"slug": FEATURED_SET, "name": row["name"] if row else None, "release_date": None}
        else:
            if not column_exists(cursor, "tracked_sets", "release_date"):
                return {"set": None, "cards": [], "reason": "no release dates yet"}
            cursor.execute("""
                SELECT t.slug, t.name, t.release_date FROM tracked_sets t
                WHERE t.active = 1 AND t.release_date IS NOT NULL
                  AND EXISTS (SELECT 1 FROM market_cards m WHERE m.set_slug = t.slug AND m.avg1d IS NOT NULL
                              AND m.last_synced >= NOW() - INTERVAL %s DAY)
                  AND NOT EXISTS (SELECT 1 FROM market_cards j WHERE j.set_slug = t.slug AND j.name LIKE %s)
                ORDER BY t.release_date DESC LIMIT 1
            """, (MARKET_FRESH_DAYS, "%(Japanese)%"))
            found = cursor.fetchone()
            if not found:
                return {"set": None, "cards": [], "reason": "no dated English set with prices yet"}
        cursor.execute("""
            SELECT poketrace_id, name, set_name, card_number, rarity, image_url, avg1d, sale_count
            FROM market_cards WHERE set_slug = %s AND avg1d IS NOT NULL AND last_synced >= NOW() - INTERVAL %s DAY
            ORDER BY avg1d DESC LIMIT 12
        """, (found["slug"], MARKET_FRESH_DAYS))
        cards = [{"poketrace_id": r["poketrace_id"], "name": r["name"], "set_name": r["set_name"],
                  "card_number": r["card_number"], "rarity": r["rarity"], "image_url": r["image_url"],
                  "price": float(r["avg1d"]), "sale_count": r["sale_count"]} for r in cursor.fetchall()]
        cards = sorted(tcg_prices.overlay(cursor, cards), key=lambda c: -(c["price"] or 0))  # TCGplayer Market, still highest first
        if not cards:
            # e.g. the featured set isn't tracked yet: add it with load_all_sets.py, then wait for the 3 AM sweep
            return {"set": None, "cards": [], "reason": f"no priced cards yet for {found['slug']}"}
        released = found["release_date"]
        return {"set": {"slug": found["slug"], "name": found["name"] or cards[0]["set_name"],
                        "release_date": released.isoformat() if released else None,
                        "featured": bool(FEATURED_SET)},
                "cards": cards}
    except Exception:
        return {"error": server_error("new_set")}, 500
    finally:
        cursor.close()
        conn.close()


@app.route("/discovery")
@limiter.limit("120 per minute;5000 per day")
def discovery():
    """Top gainers, losers, most-traded. Public market data.
    Query params: ?set=<slug>&window=7d|30d"""
    set_slug = request.args.get("set") or None
    window = request.args.get("window", "30d")
    pct_col = "pct_7d" if window == "7d" else "pct_30d"

    MIN_PRICE = 10
    MIN_SALES = 50
    LIMIT = 10

    conn = mysql.connector.connect(**db_config)
    cursor = conn.cursor(dictionary=True)
    try:
        where = """
            WHERE avg1d IS NOT NULL AND avg30d IS NOT NULL AND avg7d IS NOT NULL
              AND avg30d >= %s AND sale_count >= %s
              AND last_synced >= NOW() - INTERVAL %s DAY
        """
        params = [MIN_PRICE, MIN_SALES, MARKET_FRESH_DAYS]
        if set_slug:
            where += " AND set_slug = %s"
            params.append(set_slug)

        base = """
            SELECT poketrace_id, name, set_name, set_slug, card_number, rarity, image_url,
                   avg1d, avg7d, avg30d, sale_count,
                   ROUND(((avg1d - avg30d) / avg30d) * 100, 1) AS pct_30d,
                   ROUND(((avg1d - avg7d) / avg7d) * 100, 1) AS pct_7d
            FROM market_cards
        """ + where

        cursor.execute(base + f" ORDER BY {pct_col} DESC LIMIT %s", params + [LIMIT])
        gainers = cursor.fetchall()

        cursor.execute(base + f" ORDER BY {pct_col} ASC LIMIT %s", params + [LIMIT])
        losers = cursor.fetchall()

        # "Most sold": PokeTrace's sale_count is a lifetime total, so the last 30 days come from the
        # daily snapshots the sweep keeps (migration 006): today's count minus the oldest one in the window.
        # No snapshots yet -> rank by lifetime sales and say so (volume_window_days = None).
        volume_days = None
        if table_exists(cursor, "market_card_sales_daily"):
            cursor.execute("SELECT MIN(day) AS d, DATEDIFF(CURDATE(), MIN(day)) AS n FROM market_card_sales_daily "
                           "WHERE day >= CURDATE() - INTERVAL 30 DAY")
            snap = cursor.fetchone()
            if snap and snap["d"] and snap["n"] >= 1:
                volume_days = int(snap["n"])
                cursor.execute(
                    "SELECT b.*, b.sale_count - s.sale_count AS sold_window FROM (" + base + ") b "
                    "JOIN market_card_sales_daily s ON s.poketrace_id = b.poketrace_id AND s.day = %s "
                    "WHERE b.sale_count - s.sale_count > 0 ORDER BY sold_window DESC LIMIT %s",
                    params + [snap["d"], LIMIT])
                volume = cursor.fetchall()
        if volume_days is None:
            cursor.execute(base + " ORDER BY sale_count DESC LIMIT %s", params + [LIMIT])
            volume = cursor.fetchall()

        def clean(rows):
            out = []
            for r in rows:
                out.append({
                    "poketrace_id": r["poketrace_id"],
                    "name": r["name"],
                    "set_name": r["set_name"],
                    "set_slug": r["set_slug"],
                    "card_number": r["card_number"],
                    "rarity": r["rarity"],
                    "image_url": r["image_url"],
                    "price": float(r["avg1d"]) if r["avg1d"] is not None else None,
                    "pct_30d": float(r["pct_30d"]) if r["pct_30d"] is not None else None,
                    "pct_7d": float(r["pct_7d"]) if r["pct_7d"] is not None else None,
                    "sale_count": r["sale_count"],
                    "sold_window": int(r["sold_window"]) if r.get("sold_window") is not None else None,
                })
            return tcg_prices.overlay(cursor, out)  # TCGplayer Market when we have one (price_source says which)

        meta_sql = "SELECT MAX(last_synced) AS synced, COUNT(*) AS total FROM market_cards"
        if set_slug:
            cursor.execute(meta_sql + " WHERE set_slug = %s", (set_slug,))
        else:
            cursor.execute(meta_sql)
        meta = cursor.fetchone()

        return {
            "gainers": clean(gainers),
            "losers": clean(losers),
            "volume": clean(volume),
            "window": window,
            "volume_window_days": volume_days,
            "set": set_slug,
            "last_synced": utc_iso(meta["synced"]),
            "cards_tracked": meta["total"],
        }
    except Exception:
        return {"error": server_error("discovery")}, 500
    finally:
        cursor.close()
        conn.close()




# ---- Honest condition prices ----
# The rules themselves (condition_summary, graded_summary, LOW_DATA_SALES, ...) live in price_rules.py.
# The card page shows, for each condition: TCGplayer's price, how many TCGplayer sales backed it in the
# last 30 days, and a status. PokeTrace's own saleCount is a LIFETIME total, so it can't tell a busy card
# from one that last sold a year ago; the 30-day count comes from each condition's daily history.
#   ok    10+ TCGplayer sales in 30 days
#   low   1-9 sales: price shown, marked "Low data"
#   none  0 sales: TCGplayer keeps re-publishing its last price every day, so we show "No recent sales"
#         instead of that carried-forward number. We never make up a price.
# That's 6 PokeTrace requests per card (1 detail + 5 histories), so the result is kept for 6 hours in a
# small file per card, shared by all gunicorn workers and kept across restarts.
PRICE_CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cache", "card-prices")
PRICE_CACHE_SECONDS = 6 * 3600
PRICE_CACHE_VERSION = 3   # bump when the cached summary's shape changes
PRICE_CACHE_SHORT = 30 * 60   # a summary made without sale counts (budget guard) is retried sooner
PRICE_TIME_LIMIT = 20         # seconds for ALL PokeTrace calls of one card-prices request (it can make 6 in a row)
PT_RESERVE = 1500             # below this many PokeTrace requests left today, skip the 5 history calls


def _price_cache_path(poketrace_id):
    import hashlib
    # The version is part of the name, so a change to the summary's shape never reads an older file
    return os.path.join(PRICE_CACHE_DIR, f"v{PRICE_CACHE_VERSION}-" + hashlib.sha1(poketrace_id.encode()).hexdigest() + ".json")


def read_price_cache(poketrace_id):
    """The card page's cached summary if it hasn't expired, else None. Never calls PokeTrace."""
    import json
    try:
        with open(_price_cache_path(poketrace_id)) as f:
            hit = json.load(f)
        return hit if hit.get("expires", 0) > time.time() else None
    except (OSError, ValueError):
        return None


def cached_condition_prices(poketrace_id):
    """The card's condition summary, from the 6-hour file cache or fresh from PokeTrace. None if PokeTrace fails."""
    import json
    path = _price_cache_path(poketrace_id)
    hit = read_price_cache(poketrace_id)
    if hit:
        return hit

    started = time.monotonic()
    status, detail = poketrace_get(f"/cards/{poketrace_id}")
    if status != 200 or not detail:
        return None
    detail = detail.get("data", {}) or {}
    remaining = PT_REMAINING["value"]
    counts = remaining is None or remaining >= PT_RESERVE
    histories = {}
    unloaded = []
    if counts:
        for cond in CONDITION_KEYS:
            # One time limit for the whole card: up to 5 history calls in a row used to hold a worker for 15 s each. When the time
            # is up (or a call fails) the rest are left as "not loaded", never as "no sales"; that summary is kept only briefly.
            left = PRICE_TIME_LIMIT - (time.monotonic() - started)
            if left < 1:
                unloaded.append(cond)
                continue
            try:
                h_status, hist = poketrace_get(f"/cards/{poketrace_id}/prices/{cond}/history",
                                               params={"period": "all", "limit": 60}, timeout=min(15, left))
            except requests.exceptions.RequestException:
                unloaded.append(cond)
                continue
            if h_status == 200 and hist:
                histories[cond] = hist.get("data", []) or []
            else:
                unloaded.append(cond)
        if unloaded:
            app.logger.warning("card prices: %s not loaded for %s", ",".join(unloaded), poketrace_id)
        counts = len(unloaded) < len(CONDITION_KEYS)       # none loaded = same as the budget guard: no counts at all
        if not counts:
            unloaded = []
    else:
        app.logger.warning("PokeTrace budget low (%s left): condition prices without sale counts", remaining)

    from datetime import datetime, timezone
    result = {
        "conditions": condition_summary(detail, histories, datetime.now(timezone.utc).date(), unloaded=unloaded),
        "graded": graded_summary(detail, datetime.now(timezone.utc).date()),
        "counts_available": counts,
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "expires": time.time() + (PRICE_CACHE_SECONDS if counts and not unloaded else PRICE_CACHE_SHORT),
    }
    try:  # write to a temp file, then rename: another worker never reads a half-written file
        os.makedirs(PRICE_CACHE_DIR, exist_ok=True)
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(result, f)
        os.replace(tmp, path)
    except OSError:
        app.logger.warning("could not write the price cache")
    return result


def lp_signs_for_page(conds, nm_market=None):
    """Lightly played plus and minus for the card page, made from the same sales as the five conditions. None until the LP+/LP- database change is made."""
    if not signs_supported():
        return None
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc).date()
    out = {}
    for sign in price_rules.SIGNS:
        r = price_rules.lp_sign_price(sign, conds, today, nm_market)
        out[sign] = {"name": price_rules.SIGN_NAMES[sign], "price": r["price"], "status": r["status"], "reason": r["reason"],
                     "note": price_rules.sign_note(r), "source": r["source"], "plain_price": r["plain_price"]}
    return out


@app.route("/card-prices/<path:poketrace_id>")
@limiter.limit("60 per minute")
@shared_limiter.limit(lambda: pt_daily_cap(), key_func=visitor_key, scope="pt-spend")
def card_prices(poketrace_id):
    """Every condition's price with its 30-day sale count and status, plus the chosen condition's
    recent sales. Public market data. Query: ?condition=NEAR_MINT|LIGHTLY_PLAYED|..."""
    if not valid_poketrace_id(poketrace_id):
        return {"error": "Card not found"}, 404
    condition = request.args.get("condition", "NEAR_MINT")
    if condition not in CONDITION_KEYS:
        condition = "NEAR_MINT"
    try:
        data = cached_condition_prices(poketrace_id)
        if data is None:
            if pt_spending_paused():
                return {"error": PAUSED_MESSAGE}, 503
            return {"error": "Price service is busy. Try again in a minute."}, 502
        conds = data["conditions"]
        chosen = conds[condition]
        headline = None  # TCGplayer Market from our own database (TCGCSV), never fetched from the browser
        nm_market = None  # the same price a Near mint copy is valued at (3 days fresh): the Near mint price shown next to plus/minus
        try:
            conn = mysql.connector.connect(**db_config)
            cursor = conn.cursor(dictionary=True)
            headline = tcg_prices.card_headline(cursor, poketrace_id)
            nm_market = tcg_prices.market_for_card(cursor, poketrace_id)
            cursor.close()
            conn.close()
        except Exception:
            app.logger.warning("tcgplayer headline lookup failed")
        return {
            "tcgplayer": headline,
            "condition": condition,
            "price": chosen["price"],
            "prices": {c: v["price"] for c, v in conds.items()},  # older pages read this
            "sales": chosen["sales"][:10],
            "conditions": {c: {k: v for k, v in e.items() if k != "sales"} for c, e in conds.items()},
            "lp_signs": lp_signs_for_page(conds, nm_market),
            "graded": data.get("graded", []),
            "counts_available": data["counts_available"],
            "low_data_below": LOW_DATA_SALES,
            "window_days": SALES_WINDOW_DAYS,
            "fetched_at": data["fetched_at"],
        }
    except Exception:
        return {"error": server_error("card_prices")}, 500


import shares  # share links: limits, watchlist, guests, live view (migration 009)
shares.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error, value_sql=value_sql,
                value_item=value_item, paid_nullable=paid_nullable, known_paid=known_paid)

import friends  # invite links and friends (migration 008)
friends.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error,
                 value_sql=value_sql, value_item=value_item)
import friend_requests  # ask someone by their exact username (migration 019)
friend_requests.init_app(app, db_config=db_config, server_error=server_error)

import friend_trades  # trade offers between friends (migration 014)
friend_trades.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error, paid_nullable=paid_nullable)

import sealed_routes  # sealed products: search, product page, what people own (migration 013)
sealed_routes.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error, parse_paid=parse_paid)
import sets_routes  # browse by set: every set, every card in a set (read-only)
sets_routes.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error)
import weekly_routes  # the weekly article: serves the edition files agents/weekly_edition.py writes (read-only)
weekly_routes.init_app(app, limiter=limiter)
import grade_routes  # Grade check in the scanner: photo gate and estimated grade from two photos (measured in the ML service, nothing saved)
grade_routes.init_app(app, limiter=limiter)
import grade_tracker  # My grade checks: numbers saved by choice, the real grade entered later (migration 016; hidden until it has run)
grade_tracker.init_app(app, db_config=db_config, limiter=limiter, server_error=server_error)
import browse_budget  # one daily budget of cards across every price page that needs no login (after all routes exist)
browse_budget.init_app(app, limiter=limiter, shared_limiter=shared_limiter, visitor_key=visitor_key, client_ip=client_ip, via_tunnel=via_tunnel)


if __name__ == "__main__":
    # Debug mode is controlled by .env — MUST be false in production.
    # Flask's debugger allows remote code execution if exposed publicly.
    debug_mode = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    app.run(host="0.0.0.0", port=5050, debug=debug_mode)