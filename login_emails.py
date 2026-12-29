"""Account emails: the welcome email with a "confirm my email" link, the "new login" email for new devices, and the routes behind them.

Safe by default, in two layers:
  - no RESEND_API_KEY in .env  -> nothing is sent, Settings does not offer "Send the link", signup and login work as before;
  - migration 018 not run yet  -> supported() is False and every function here does nothing (devices are not even remembered).
Nothing here can make a signup or a login fail: the callers wrap it, and the emails go out in the background.
Failures are logged without the address or the link.

  GET  /api/confirm-email/status?token=  {"state": "ok"|"used"|"expired"|"unknown"}   only LOOKS; mail scanners open links by themselves
  POST /api/confirm-email   {"token"}    the Confirm button: confirms the address if the link is valid, unused and not expired
  POST /api/resend-confirmation          (logged in) a new confirm email, at most 3 per hour per account

What is stored (migration 018): users.email_confirmed_at; email_confirmations (only the SHA-256 hash of the link's secret, 3 days, once);
known_devices (only the SHA-256 hash of a long random cookie, first and last seen, at most 20 per account, dropped after a year unused);
account_mail_log (which emails were sent when, only to keep the limits). No IP address and no location is stored or put in an email.
"""
import hashlib
import json_input
import re
import secrets
import time
from datetime import datetime, timezone

import mysql.connector
from flask import after_this_request, request
from flask_login import current_user, login_required

import mailer
from alerts.rules import SITE

CONFIRM_DAYS = 3
RESEND_PER_HOUR = 3
NEWDEVICE_PER_DAY = 3
MAX_DEVICES = 20
DEVICE_COOKIE = "bdev"
DEVICE_COOKIE_DAYS = 400                   # browsers cap a cookie's life at about this anyway
DEVICE_UNUSED_DAYS = 365
TOKEN_SHAPE = re.compile(r"^[A-Za-z0-9_-]{20,200}$")
BAD_LINK = "This link is invalid or has expired. You can ask for a new one in Settings."
TOO_MANY = "You asked for the email a few times already. Please wait an hour and try again."

_STATE = {"yes": False, "checked": 0.0}
_CFG = {}


def hash_secret(value):
    return hashlib.sha256((value or "").encode("utf-8")).hexdigest()


def sender_ready():
    return mailer.sender_ready()


# ------------------------------------------------------------------ is migration 018 there?
def _exists(cur, table, column=None):
    if column:
        cur.execute("SELECT COUNT(*) FROM information_schema.columns WHERE table_schema = DATABASE() AND table_name = %s AND column_name = %s", (table, column))
    else:
        cur.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = %s", (table,))
    row = cur.fetchone()
    n = row[0] if not isinstance(row, dict) else list(row.values())[0]
    return n > 0


def supported(cursor=None):
    """True once migration 018 has been run (the column and the three tables exist). Remembered once true; asked again at most every 30 s while false."""
    if _STATE["yes"]:
        return True
    if time.time() - _STATE["checked"] < 30:
        return False
    conn = None
    try:
        if cursor is None:
            conn = mysql.connector.connect(**_CFG["db"])
            cursor = conn.cursor()
        ok = (_exists(cursor, "users", "email_confirmed_at") and _exists(cursor, "email_confirmations")
              and _exists(cursor, "known_devices") and _exists(cursor, "account_mail_log"))
    except Exception:
        return False
    finally:
        if conn is not None:
            conn.close()
    _STATE["checked"] = time.time()
    _STATE["yes"] = bool(ok)
    return bool(ok)


def sending_available():
    """Emails can really go out: a key is set AND migration 018 has been run."""
    return sender_ready() and supported()


# ------------------------------------------------------------------ the emails
def _from():
    return mailer.from_address("ACCOUNT_FROM_EMAIL", "RESET_FROM_EMAIL")


def build_confirm_email(to, link, kind="welcome"):
    """kind 'welcome' (right after signup): says the account was made. kind 'confirm' (asked for again from Settings): says someone asked to confirm.
    Nothing a stranger can choose (a username, say) goes in either: anybody can type any address into the signup form."""
    if kind == "welcome":
        subject = "Your Buynder account has been made"
        first = "Your Buynder account has been made with this email address."
        last = "If you did not make a Buynder account, you can ignore this email. Nothing happens unless the button is pressed."
    else:
        subject = "Confirm your email for Buynder"
        first = "Someone asked to confirm this email address for a Buynder account."
        last = "If that was not you, you can ignore this email. Nothing happens unless the button is pressed."
    text = (f"{first}\n\n"
            f"Please confirm that this email is yours. Open this link and press the Confirm button (the link works once and stops working after {CONFIRM_DAYS} days):\n{link}\n\n"
            f"{last}")
    html = (f"<p>{first}</p>"
            f"<p>Please confirm that this email is yours:<br><a href=\"{link}\">Confirm my email</a><br>"
            f"The link works once and stops working after {CONFIRM_DAYS} days. On the page that opens, press the Confirm button.</p>"
            f"<p>{last}</p>")
    return {"from": _from(), "to": [to], "subject": subject, "text": text, "html": html}


def build_newdevice_email(to, when_utc):
    text = (f"A new device logged in to your Buynder account on {when_utc}.\n\n"
            f"If that was you, there is nothing to do.\n"
            f"If it was not you, change your password now: {SITE}/forgot-password")
    html = (f"<p>A new device logged in to your Buynder account on {when_utc}.</p>"
            f"<p>If that was you, there is nothing to do.<br>"
            f"If it was not you, <a href=\"{SITE}/forgot-password\">change your password now</a>.</p>")
    return {"from": _from(), "to": [to], "subject": "New login to your Buynder account", "text": text, "html": html}


def deliver(message):
    """One place that sends (tests replace this with a fake). Never raises."""
    return mailer.deliver(message)


def _log(msg):
    if _CFG.get("app") is not None:
        _CFG["app"].logger.warning(msg)


# ------------------------------------------------------------------ confirm links
def issue_and_send_confirmation(uid, email, kind="welcome"):
    """New confirm link for this account (older unused ones are retired), then the email. Own connection: runs in the background.
    Never raises; logs without the address or the link."""
    try:
        conn = mysql.connector.connect(**_CFG["db"])
        try:
            cur = conn.cursor()
            if not supported(cur):
                return
            token = secrets.token_urlsafe(32)
            cur.execute("UPDATE email_confirmations SET used_at = NOW() WHERE user_id = %s AND used_at IS NULL", (uid,))
            cur.execute("INSERT INTO email_confirmations (user_id, token_hash, expires_at) VALUES (%s, %s, NOW() + INTERVAL %s DAY)",
                        (uid, hash_secret(token), CONFIRM_DAYS))
            cur.execute("INSERT INTO account_mail_log (user_id, kind) VALUES (%s, %s)", (uid, kind))
            conn.commit()
            cur.close()
        finally:
            conn.close()
        if not deliver(build_confirm_email(email, f"{SITE}/confirm-email?token={token}", kind)):
            _log("account email: the confirm email was not accepted by the mail service")
    except Exception:
        _log("account email: could not create or send a confirm link")


def welcome(uid, email):
    """After a successful signup. Only when email can be sent; runs in the background so signup never waits or fails because of email."""
    if sender_ready():
        try:
            mailer.background(issue_and_send_confirmation, uid, email, "welcome")
        except Exception:
            _log("account email: could not start the welcome email")


def link_state(cur, token):
    """'ok' (valid and unused), 'used', 'expired' or 'unknown' for a link's secret. Changes nothing."""
    if not token or not TOKEN_SHAPE.match(token):
        return "unknown"
    cur.execute("SELECT used_at, (expires_at > NOW()) AS live FROM email_confirmations WHERE token_hash = %s", (hash_secret(token),))
    row = cur.fetchone()
    if not row:
        return "unknown"
    used_at, live = (row["used_at"], row["live"]) if isinstance(row, dict) else (row[0], row[1])
    if used_at is not None:
        return "used"
    return "ok" if live else "expired"


def clear_confirmed(cur, uid):
    """Call this wherever an account's email address can be changed: the new address is not confirmed yet. (No such place exists today.)"""
    if supported(cur):
        cur.execute("UPDATE users SET email_confirmed_at = NULL WHERE id = %s", (uid,))
        cur.execute("UPDATE email_confirmations SET used_at = NOW() WHERE user_id = %s AND used_at IS NULL", (uid,))


def email_confirmed(cur, uid):
    """True / False, or None before migration 018."""
    if not supported(cur):
        return None
    cur.execute("SELECT email_confirmed_at IS NOT NULL AS ok FROM users WHERE id = %s", (uid,))
    row = cur.fetchone()
    if not row:
        return None
    return bool(row["ok"] if isinstance(row, dict) else row[0])


# ------------------------------------------------------------------ devices and the "new login" email
def _count(cur, sql, args):
    cur.execute(sql, args)
    row = cur.fetchone()
    return int(row[0] if not isinstance(row, dict) else list(row.values())[0])


def device_token():
    """This browser's device marker from its cookie, or a new random one. -> (token, is_from_cookie)"""
    raw = request.cookies.get(DEVICE_COOKIE) or ""
    if TOKEN_SHAPE.match(raw):
        return raw, True
    return secrets.token_urlsafe(32), False


def _set_device_cookie(app, token):
    secure = app.session_interface.get_cookie_secure(app)

    @after_this_request
    def _cookie(resp):
        resp.set_cookie(DEVICE_COOKIE, token, max_age=DEVICE_COOKIE_DAYS * 86400, httponly=True, samesite="Lax", secure=secure, path="/")
        return resp


def record_device(cur, uid, token, silent=False):
    """Remember this device for this account. -> True when it is NEW and the account already had other devices (so an email is due).
    The first device an account ever records (signup, or the first login of an account made before this feature) is silent."""
    h = hash_secret(token)
    cur.execute("SELECT id FROM known_devices WHERE user_id = %s AND device_hash = %s", (uid, h))
    if cur.fetchone():
        cur.execute("UPDATE known_devices SET last_seen = NOW() WHERE user_id = %s AND device_hash = %s", (uid, h))
        return False
    had_any = _count(cur, "SELECT COUNT(*) FROM known_devices WHERE user_id = %s", (uid,)) > 0
    cur.execute("INSERT IGNORE INTO known_devices (user_id, device_hash) VALUES (%s, %s)", (uid, h))
    fresh = cur.rowcount == 1
    cur.execute("DELETE FROM known_devices WHERE user_id = %s AND last_seen < NOW() - INTERVAL %s DAY", (uid, DEVICE_UNUSED_DAYS))
    cur.execute("DELETE FROM known_devices WHERE user_id = %s AND id NOT IN "
                "(SELECT id FROM (SELECT id FROM known_devices WHERE user_id = %s ORDER BY last_seen DESC, id DESC LIMIT %s) keep)",
                (uid, uid, MAX_DEVICES))
    return fresh and had_any and not silent


def after_login(app, uid, email, signup=False):
    """Called right after a successful login or signup (the account's row is already committed). Remembers the device, sets its cookie and,
    for a NEW device of a CONFIRMED address, sends the "new login" email (at most 3 a day). Never raises."""
    conn = None
    try:
        conn = mysql.connector.connect(**_CFG["db"])
        cur = conn.cursor()
        if not supported(cur):
            return
        token, _ = device_token()
        due = record_device(cur, uid, token, silent=signup)
        send = False
        if due and sender_ready() and email_confirmed(cur, uid):
            if _count(cur, "SELECT COUNT(*) FROM account_mail_log WHERE user_id = %s AND kind = 'newdevice' AND sent_at > NOW() - INTERVAL 1 DAY", (uid,)) < NEWDEVICE_PER_DAY:
                cur.execute("INSERT INTO account_mail_log (user_id, kind) VALUES (%s, 'newdevice')", (uid,))
                send = True
        conn.commit()
        cur.close()
        _set_device_cookie(app, token)
        if send:
            when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
            mailer.background(_send_newdevice, email, when)
    except Exception:
        app.logger.warning("account email: could not record the device", exc_info=False)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _send_newdevice(email, when):
    try:
        if not deliver(build_newdevice_email(email, when)):
            _log("account email: the new-login email was not accepted by the mail service")
    except Exception:
        _log("account email: could not send the new-login email")


# ------------------------------------------------------------------ routes
def init_app(app, db_config, limiter):
    _CFG.update(app=app, db=db_config)

    def connect():
        return mysql.connector.connect(**db_config)

    @app.route("/confirm-email/status")
    @limiter.limit("60 per hour")
    def confirm_email_status():
        token = (request.args.get("token") or "").strip()
        try:
            conn = connect()
            try:
                cur = conn.cursor()
                state = link_state(cur, token) if supported(cur) else "unknown"
                cur.close()
            finally:
                conn.close()
        except Exception:
            app.logger.warning("confirm email: status lookup failed", exc_info=False)
            return {"error": "Something went wrong. Please try again."}, 500
        return {"state": state}

    @app.route("/confirm-email", methods=["POST"])
    @limiter.limit("20 per hour")
    def confirm_email():
        data = json_input.body()
        token = json_input.text(data, "token", strip=True)
        try:
            conn = connect()
            try:
                cur = conn.cursor()
                if not supported(cur):
                    cur.close()
                    return {"error": BAD_LINK, "state": "unknown"}, 400
                state = link_state(cur, token)
                if state != "ok":
                    cur.close()
                    return {"error": BAD_LINK, "state": state}, 400
                # Claim the link first, so it works once even if two requests race
                cur.execute("UPDATE email_confirmations SET used_at = NOW() WHERE token_hash = %s AND used_at IS NULL AND expires_at > NOW()", (hash_secret(token),))
                if cur.rowcount != 1:
                    conn.rollback()
                    cur.close()
                    return {"error": BAD_LINK, "state": "used"}, 400
                cur.execute("SELECT user_id FROM email_confirmations WHERE token_hash = %s", (hash_secret(token),))
                row = cur.fetchone()
                cur.execute("UPDATE users SET email_confirmed_at = NOW() WHERE id = %s AND email_confirmed_at IS NULL",
                            (row["user_id"] if isinstance(row, dict) else row[0],))
                conn.commit()
                cur.close()
            finally:
                conn.close()
        except Exception:
            app.logger.warning("confirm email: could not confirm", exc_info=False)
            return {"error": "Something went wrong. Please try again."}, 500
        return {"success": True}

    @app.route("/resend-confirmation", methods=["POST"])
    @login_required
    @limiter.limit("10 per hour")
    def resend_confirmation():
        if not sending_available():
            return {"error": "Email isn't available yet."}, 503
        try:
            conn = connect()
            try:
                cur = conn.cursor()
                if email_confirmed(cur, current_user.id):
                    cur.close()
                    return {"message": "Your email is already confirmed.", "confirmed": True}
                if _count(cur, "SELECT COUNT(*) FROM account_mail_log WHERE user_id = %s AND kind = 'resend' AND sent_at > NOW() - INTERVAL 1 HOUR", (current_user.id,)) >= RESEND_PER_HOUR:
                    cur.close()
                    return {"error": TOO_MANY}, 429
                cur.execute("INSERT INTO account_mail_log (user_id, kind) VALUES (%s, 'resend')", (current_user.id,))
                conn.commit()
                cur.close()
            finally:
                conn.close()
        except Exception:
            app.logger.warning("confirm email: resend failed", exc_info=False)
            return {"error": "Something went wrong. Please try again."}, 500
        try:
            mailer.background(issue_and_send_confirmation, current_user.id, current_user.email, "confirm")
        except Exception:
            app.logger.warning("confirm email: could not start the email", exc_info=False)
        return {"message": "We sent the link. It can take a minute."}
