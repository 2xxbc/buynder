"""Password reset by email: "Forgot password?" -> emailed single-use link -> new password.

Safe by default: nothing is sent and the routes say "not available yet" until RESEND_API_KEY is set in .env (the
same Resend account the price-alert emails will use) and migration 011 has been run. Hooked in with init_app(), so
the login and signup routes are untouched.

  POST /api/forgot-password   {"email"}            always the same answer, whether or not the email has an account
  POST /api/reset-password    {"token","password"} sets the new password if the link is valid, unused and not expired
  GET  /api/password-reset/status                  {"available": true|false}, so the page can say so before asking

What is stored: only the SHA-256 hash of the link's secret (table password_resets), valid 45 minutes, usable once.
A reset also signs out every device that was logged in (session_epoch.py, migration 012).
"""
import hashlib
import json_input
import os
import secrets

import bcrypt
import mysql.connector
import requests
from flask import request

import mailer
import security_emails
import session_epoch
from alerts.rules import SITE

RESEND_URL = mailer.RESEND_URL          # the sending itself lives in mailer.py (shared with the account emails)
TOKEN_MINUTES = 45
SAME_ANSWER = "If that email has an account, we sent a link. It works once and expires in 45 minutes."
NOT_AVAILABLE = "Password reset isn't available yet. Please contact the site owner and they will help you."
BAD_LINK = "This link is invalid or has expired. Please ask for a new one."


def sender_ready():
    """Email can be sent: a Resend key is set. (No key: everything stays off.)"""
    return mailer.sender_ready()


def hash_token(token):
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def email_key(email):
    """Rate-limit key for one email address, without keeping the address itself in memory."""
    return "pwreset-email:" + hashlib.sha256((email or "").strip().lower().encode("utf-8")).hexdigest()[:24]


def build_email(to, link):
    text = (f"Someone asked to reset the password for your Buynder account.\n\n"
            f"Open this link to choose a new password (it works once and expires in {TOKEN_MINUTES} minutes):\n{link}\n\n"
            f"If you didn't ask for this, you can ignore this email. Your password has not changed.")
    html = (f"<p>Someone asked to reset the password for your Buynder account.</p>"
            f"<p><a href=\"{link}\">Choose a new password</a><br>It works once and expires in {TOKEN_MINUTES} minutes.</p>"
            f"<p>If you didn't ask for this, you can ignore this email. Your password has not changed.</p>")
    return {"from": mailer.from_address("RESET_FROM_EMAIL"),
            "to": [to], "subject": "Reset your Buynder password", "text": text, "html": html}


def send_email(to, link, post=requests.post):
    """-> True when Resend accepted it. Never raises, never logs the address or the link."""
    return mailer.deliver(build_email(to, link), post)


def background(fn, *args):
    """Run slow work (the email) after the answer is sent, so an account that exists doesn't answer slower than one that doesn't."""
    mailer.background(fn, *args)


def init_app(app, db_config, limiter, password_problem):
    """password_problem(password) -> an error message or None: the same rules as signup."""
    def connect():
        return mysql.connector.connect(**db_config)

    def table_ready(cur):
        cur.execute("SHOW TABLES LIKE 'password_resets'")
        return cur.fetchone() is not None

    def available():
        """The key is set AND migration 011 has been run."""
        if not sender_ready():
            return False
        try:
            conn = connect()
            try:
                cur = conn.cursor()
                ok = table_ready(cur)
                cur.close()
                return ok
            finally:
                conn.close()
        except Exception:
            return False

    @app.route("/password-reset/status")
    def password_reset_status():
        return {"available": available()}

    def make_link_and_send(email):
        """For an email that has an account: new token (older ones retired), then the email. Runs in the background."""
        try:
            conn = connect()
            try:
                cur = conn.cursor()
                cur.execute("SELECT id FROM users WHERE email = %s", (email,))
                row = cur.fetchone()
                if row:
                    uid = row[0] if not isinstance(row, dict) else row["id"]
                    token = secrets.token_urlsafe(32)
                    cur.execute("UPDATE password_resets SET used_at = NOW() WHERE user_id = %s AND used_at IS NULL", (uid,))
                    cur.execute("INSERT INTO password_resets (user_id, token_hash, expires_at) VALUES (%s, %s, NOW() + INTERVAL %s MINUTE)",
                                (uid, hash_token(token), TOKEN_MINUTES))
                    conn.commit()
                    send_email(email, f"{SITE}/reset-password?token={token}")
                cur.close()
            finally:
                conn.close()
        except Exception:
            app.logger.warning("password reset: could not create or send a link", exc_info=False)

    @app.route("/forgot-password", methods=["POST"])
    @limiter.limit("5 per hour")
    @limiter.limit("3 per hour", key_func=lambda: email_key((json_input.body()).get("email")))
    def forgot_password():
        data = json_input.body()
        email = json_input.text(data, "email", strip=True).lower()
        if not available():
            return {"error": NOT_AVAILABLE, "available": False}, 503
        if "@" not in email or len(email) > 254:
            return {"message": SAME_ANSWER}                       # same answer for junk too: nothing to learn
        background(make_link_and_send, email)
        return {"message": SAME_ANSWER}

    @app.route("/reset-password", methods=["POST"])
    @limiter.limit("10 per hour")
    def reset_password():
        data = json_input.body()
        token = json_input.text(data, "token", strip=True)
        password = json_input.text(data, "password")
        if not available():
            return {"error": NOT_AVAILABLE}, 503
        if not token or len(token) > 200:
            return {"error": BAD_LINK}, 400
        try:
            conn = connect()
            try:
                cur = conn.cursor()
                # Look at the link first (it says whose password this is), check the new password against that account, THEN claim the link
                cur.execute("SELECT id, user_id FROM password_resets WHERE token_hash = %s AND used_at IS NULL AND expires_at > NOW()",
                            (hash_token(token),))
                row = cur.fetchone()
                if not row:
                    cur.close()
                    return {"error": BAD_LINK}, 400
                rid, uid = (row["id"], row["user_id"]) if isinstance(row, dict) else (row[0], row[1])
                cur.execute("SELECT username, email FROM users WHERE id = %s", (uid,))
                who = cur.fetchone()
                username, account_email = ((who["username"], who["email"]) if isinstance(who, dict) else (who[0], who[1])) if who else (None, None)
                try:
                    problem = password_problem(password, username=username, email=account_email)
                except TypeError:
                    problem = password_problem(password)            # a rule function that does not know about accounts
                if problem:
                    cur.close()
                    return {"error": problem}, 400
                cur.execute("UPDATE password_resets SET used_at = NOW() WHERE id = %s AND used_at IS NULL", (rid,))
                if cur.rowcount != 1:
                    conn.rollback()
                    cur.close()
                    return {"error": BAD_LINK}, 400
                pw_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
                cur.execute("UPDATE users SET password_hash = %s WHERE id = %s", (pw_hash, uid))
                cur.execute("UPDATE password_resets SET used_at = NOW() WHERE user_id = %s AND used_at IS NULL", (uid,))
                session_epoch.bump(cur, uid)   # signs out every device that was logged in before the reset
                conn.commit()
                cur.close()
                security_emails.password_changed(account_email)       # "Your password was changed" (background, never raises)
            finally:
                conn.close()
        except Exception:
            app.logger.exception("reset_password failed")
            return {"error": "Something went wrong. Please try again, or ask for a new link."}, 500
        return {"success": True}
