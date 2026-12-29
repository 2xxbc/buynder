#!/usr/bin/env python3
"""Email delivery for the daily alert digests (alert_outbox, channel 'email'), through Resend's HTTP API.

SWITCHED OFF until Phase 6: with EMAIL_ALERTS_ENABLED not "true" it sends nothing and exits (and the engine
doesn't queue emails either). To switch it on: a Resend account, the SPF/DKIM/DMARC records in Cloudflare, then
RESEND_API_KEY, ALERTS_FROM_EMAIL and EMAIL_ALERTS_ENABLED=true in .env.

Every email has a one-click unsubscribe: a link in the text, plus the List-Unsubscribe and List-Unsubscribe-Post
headers, so mail apps show their own "Unsubscribe" button (RFC 8058). Both lead to /alerts/unsubscribe/<token>.

    venv/bin/python -m alerts.email_sender --dry-run   # print the emails instead of sending
    venv/bin/python -m alerts.email_sender             # cron, 06:10 UTC (after the alert check)
"""
import argparse
import json
import os
import sys
from datetime import date, datetime

import requests

from alerts.common import db_connect, email_enabled, load_env, redact, table_exists
from alerts.rules import SITE, email_message

RESEND_URL = "https://api.resend.com/emails"
MAX_ATTEMPTS = 3


def unsubscribe_links(token):
    """(the page people click, the address mail apps POST to for one-click)."""
    return f"{SITE}/unsubscribe/{token}", f"{SITE}/api/alerts/unsubscribe/{token}"


def build(row):
    day = row["digest_date"] if isinstance(row["digest_date"], date) else date.fromisoformat(str(row["digest_date"]))
    page, one_click = unsubscribe_links(row["unsubscribe_token"])
    subject, text, html = email_message(json.loads(row["body"]), day, page)
    return {
        "from": os.getenv("ALERTS_FROM_EMAIL", "Buynder <alerts@buyndermarket.com>"),
        "to": [row["email"]], "subject": subject, "text": text, "html": html,
        "headers": {"List-Unsubscribe": f"<{one_click}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"},
    }


def one_pass(cur, conn, post=requests.post, out=print, dry_run=False):
    cur.execute("""
        SELECT o.id, o.user_id, o.digest_date, o.body, o.attempts, u.email, s.unsubscribe_token, s.delivery
        FROM alert_outbox o JOIN users u ON u.id = o.user_id LEFT JOIN alert_settings s ON s.user_id = o.user_id
        WHERE o.status = 'queued' AND o.channel = 'email' ORDER BY o.id LIMIT 100
    """)
    counts = {"sent": 0, "failed": 0, "retry": 0, "skipped": 0}
    for row in cur.fetchall():
        # Unsubscribed (or no address) since it was queued: don't send
        if not row["email"] or not row["unsubscribe_token"] or row["delivery"] not in (None, "email", "both"):
            cur.execute("UPDATE alert_outbox SET status = 'failed', last_error = 'unsubscribed or no address' WHERE id = %s", (row["id"],))
            conn.commit()
            counts["skipped"] += 1
            continue
        msg = build(row)
        if dry_run:
            out(f"--- would email user {row['user_id']}: {msg['subject']} ---\n{msg['text']}")
            continue
        try:
            r = post(RESEND_URL, json=msg, timeout=20,
                     headers={"Authorization": f"Bearer {os.getenv('RESEND_API_KEY', '')}"})
            code, err = r.status_code, None if r.status_code < 300 else f"HTTP {r.status_code}"
        except requests.RequestException as e:
            code, err = None, type(e).__name__
        if code and code < 300:
            cur.execute("UPDATE alert_outbox SET status = 'sent', sent_at = NOW(), attempts = attempts + 1 WHERE id = %s", (row["id"],))
            counts["sent"] += 1
        elif code and 400 <= code < 500 and code != 429:     # a bad address or a rejected message: retrying won't help
            cur.execute("UPDATE alert_outbox SET status = 'failed', attempts = attempts + 1, last_error = %s WHERE id = %s", (err, row["id"]))
            counts["failed"] += 1
        else:                                              # 429 / 5xx / network: try again next run
            last = row["attempts"] + 1 >= MAX_ATTEMPTS
            cur.execute("UPDATE alert_outbox SET attempts = attempts + 1, last_error = %s, status = %s WHERE id = %s",
                        (redact(err), "failed" if last else "queued", row["id"]))
            counts["failed" if last else "retry"] += 1
        conn.commit()
    out(f"[{datetime.now().isoformat(timespec='seconds')}] email digests: {counts}")
    return counts


def main():
    ap = argparse.ArgumentParser(description="Send queued alert digests by email (only when switched on)")
    ap.add_argument("--dry-run", action="store_true", help="print the emails instead of sending")
    args = ap.parse_args()
    load_env()
    if not email_enabled() and not args.dry_run:
        print("Email alerts are switched off (EMAIL_ALERTS_ENABLED is not true). Nothing sent.")
        return
    if not os.getenv("RESEND_API_KEY") and not args.dry_run:
        sys.exit("RESEND_API_KEY is not set in .env.")
    conn = db_connect()
    cur = conn.cursor(dictionary=True)
    try:
        if table_exists(cur, "alert_outbox"):
            one_pass(cur, conn, dry_run=args.dry_run)
        else:
            print("alert_outbox doesn't exist yet (migration 003 not run).")
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
