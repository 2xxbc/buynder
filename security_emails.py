"""Security emails, sent through mailer.py (nothing is sent without a Resend key).

"Your password was changed" goes out after a password change in Settings and after a reset. It holds no link that logs anyone in: only plain
words about what to do if it was not you, and the address of the public "forgot password" page. It never contains the username or the password.
Sent in the background, never raises, never logs the address.
"""
import mailer
from alerts.rules import SITE


def build_password_changed_email(to):
    text = ("The password for your Buynder account was just changed.\n\n"
            "If that was you, there is nothing to do.\n\n"
            f"If it was not you, set a new password now at {SITE}/forgot-password. That also signs every device out. "
            "Also check that your email account is safe, because that is where a reset link goes.")
    html = ("<p>The password for your Buynder account was just changed.</p>"
            "<p>If that was you, there is nothing to do.</p>"
            f"<p>If it was not you, set a new password now at {SITE}/forgot-password. That also signs every device out. "
            "Also check that your email account is safe, because that is where a reset link goes.</p>")
    return {"from": mailer.from_address("ACCOUNT_FROM_EMAIL", "RESET_FROM_EMAIL"), "to": [to], "subject": "Your Buynder password was changed", "text": text, "html": html}


def password_changed(to):
    """Send it in the background. Returns nothing and never raises (a failing email must not undo a password change)."""
    try:
        if not to or not mailer.sender_ready():
            return
        message = build_password_changed_email(to)
        mailer.background(lambda: mailer.deliver(message))
    except Exception:
        pass
