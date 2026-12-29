"""The one place that talks to Resend, shared by the password reset email and the account emails (welcome, new login).

Safe by default: with no RESEND_API_KEY in .env, sender_ready() is False, nothing is sent, and callers behave as if
email did not exist. Nothing here ever raises, and nothing here logs an address or a link.
"""
import os
import threading

import requests

RESEND_URL = "https://api.resend.com/emails"


def sender_ready():
    """Email can be sent: a Resend key is set. (No key: everything stays off.)"""
    return bool(os.getenv("RESEND_API_KEY", "").strip())


def from_address(*env_names):
    """The From line: the first of these .env names that is set, else ALERTS_FROM_EMAIL, else the site's no-reply address."""
    for name in env_names + ("ALERTS_FROM_EMAIL",):
        if os.getenv(name):
            return os.getenv(name)
    return "Buynder <noreply@buyndermarket.com>"


def deliver(message, post=requests.post):
    """Send one message dict ({from, to, subject, text, html}) through Resend. -> True when Resend accepted it. Never raises."""
    try:
        r = post(RESEND_URL, json=message, timeout=20,
                 headers={"Authorization": f"Bearer {os.getenv('RESEND_API_KEY', '')}"})
        return r.status_code < 300
    except requests.RequestException:
        return False


def background(fn, *args):
    """Run slow work (the email) after the answer is sent, so an account that exists doesn't answer slower than one that doesn't."""
    threading.Thread(target=fn, args=args, daemon=True).start()
