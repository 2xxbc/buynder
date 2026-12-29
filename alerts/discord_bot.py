#!/usr/bin/env python3
"""The Buynder Discord bot: sends each queued daily digest (alert_outbox, channel 'discord') as a direct message.

A separate bot from the Pi's LazyAssistant, with its own token (DISCORD_BOT_TOKEN). It only uses Discord's REST API
(open a DM channel, post one message), so it needs no extra packages and no always-on gateway connection. People
can get its DMs because linking their account adds them to the Buynder server (OAuth scope guilds.join).

Rate limits: at most one DM per second, Discord's X-RateLimit-* headers are respected, and a 429 waits retry_after
seconds and tries that request again (3 times at most). A user who blocks DMs (Discord error 50007) is NOT retried:
the digest is marked failed and alert_settings.dm_problem makes the site show a banner explaining how to allow DMs.
Other errors are retried on the next pass, at most MAX_ATTEMPTS times in total.

    venv/bin/python -m alerts.discord_bot            # the service (systemd buynder-alert-bot): checks every minute
    venv/bin/python -m alerts.discord_bot --once     # one pass, then exit (for testing)
"""
import argparse
import json
import os
import signal
import sys
import time
from datetime import date, datetime

import requests

from alerts.common import alerts_enabled, db_connect, load_env, new_token, redact, table_exists
from alerts.rules import discord_message

API = "https://discord.com/api/v10"
POLL_SECONDS = 60
MIN_GAP = 1.0                 # seconds between DMs, well under Discord's limits
MAX_ATTEMPTS = 3
MAX_429_RETRIES = 3
USER_AGENT = "DiscordBot (https://buyndermarket.com, 1.0) BuynderAlerts"
STOP = {"now": False}


class Fatal(Exception):
    """The bot token is wrong or missing: stop instead of burning everyone's attempts."""


class Discord:
    def __init__(self, token, session=None, sleep=time.sleep):
        self.s = session or requests.Session()
        self.s.headers.update({"Authorization": f"Bot {token}", "User-Agent": USER_AGENT})
        self.sleep = sleep
        self.last_send = 0.0

    def call(self, method, path, body):
        """One request, waiting out 429s. Returns (status, json)."""
        for _ in range(MAX_429_RETRIES + 1):
            r = self.s.request(method, API + path, json=body, timeout=15)
            if r.status_code == 429:
                try:
                    wait = float(r.json().get("retry_after", 1))
                except ValueError:
                    wait = float(r.headers.get("Retry-After", 1))
                self.sleep(min(max(wait, 0.5), 60))
                continue
            # The bucket is empty: wait until it refills before the next request
            if r.headers.get("X-RateLimit-Remaining") == "0":
                self.sleep(min(float(r.headers.get("X-RateLimit-Reset-After", 1)), 60))
            try:
                data = r.json() if r.content else {}
            except ValueError:
                data = {}
            return r.status_code, data
        return 429, {"message": "still rate limited"}

    def send_dm(self, discord_id, content):
        """('sent' | 'dms_closed' | 'not_found' | 'retry', detail)."""
        gap = MIN_GAP - (time.monotonic() - self.last_send)
        if gap > 0:
            self.sleep(gap)
        self.last_send = time.monotonic()
        status, ch = self.call("POST", "/users/@me/channels", {"recipient_id": str(discord_id)})
        if status == 401:
            raise Fatal("Discord rejected the bot token (401). Check DISCORD_BOT_TOKEN in .env.")
        if status in (400, 404):
            return "not_found", f"open DM: HTTP {status}"
        if status != 200 or not ch.get("id"):
            return "retry", f"open DM: HTTP {status}"
        status, msg = self.call("POST", f"/channels/{ch['id']}/messages",
                                {"content": content, "allowed_mentions": {"parse": []}})
        if status == 200:
            return "sent", msg.get("id", "")
        if status == 401:
            raise Fatal("Discord rejected the bot token (401). Check DISCORD_BOT_TOKEN in .env.")
        if status == 403 and msg.get("code") == 50007:      # "Cannot send messages to this user"
            return "dms_closed", "Discord 50007: DMs closed or not in a shared server"
        if 400 <= status < 500 and status != 429:
            return "not_found", f"send: HTTP {status} code {msg.get('code')}"
        return "retry", f"send: HTTP {status}"


def set_problem(cur, user_id, problem):
    """The banner flag: 'dms_closed' to show it, None to clear it."""
    cur.execute("INSERT INTO alert_settings (user_id, unsubscribe_token, dm_problem, dm_problem_at) VALUES (%s, %s, %s, %s) "
                "ON DUPLICATE KEY UPDATE dm_problem = VALUES(dm_problem), dm_problem_at = VALUES(dm_problem_at)",
                (user_id, new_token(), problem, datetime.now() if problem else None))


def one_pass(cur, conn, discord, out=print, dry_run=False):
    cur.execute("""
        SELECT o.id, o.user_id, o.digest_date, o.body, o.attempts, d.discord_id
        FROM alert_outbox o LEFT JOIN discord_links d ON d.user_id = o.user_id
        WHERE o.status = 'queued' AND o.channel = 'discord'
        ORDER BY o.id LIMIT 50
    """)
    rows = cur.fetchall()
    counts = {"sent": 0, "dms_closed": 0, "failed": 0, "retry": 0}
    for row in rows:
        if STOP["now"]:
            break
        if not row["discord_id"]:                           # unlinked since it was queued
            cur.execute("UPDATE alert_outbox SET status = 'failed', last_error = 'Discord not linked' WHERE id = %s", (row["id"],))
            conn.commit()
            counts["failed"] += 1
            continue
        day = row["digest_date"] if isinstance(row["digest_date"], date) else date.fromisoformat(str(row["digest_date"]))
        content = discord_message(json.loads(row["body"]), day)
        if dry_run:
            out(f"--- would DM user {row['user_id']} ({len(content)} characters) ---\n{content}")
            continue
        result, detail = discord.send_dm(row["discord_id"], content)
        if result == "sent":
            cur.execute("UPDATE alert_outbox SET status = 'sent', sent_at = NOW(), attempts = attempts + 1 WHERE id = %s", (row["id"],))
            set_problem(cur, row["user_id"], None)
        elif result in ("dms_closed", "not_found"):          # don't retry: it can't work until the user acts
            cur.execute("UPDATE alert_outbox SET status = 'failed', attempts = attempts + 1, last_error = %s WHERE id = %s",
                        (detail[:120], row["id"]))
            set_problem(cur, row["user_id"], "dms_closed" if result == "dms_closed" else "discord_gone")
            counts["failed" if result == "not_found" else "dms_closed"] += 1
        else:
            last = row["attempts"] + 1 >= MAX_ATTEMPTS
            cur.execute("UPDATE alert_outbox SET attempts = attempts + 1, last_error = %s, status = %s WHERE id = %s",
                        (detail[:120], "failed" if last else "queued", row["id"]))
            counts["failed" if last else "retry"] += 1
        conn.commit()
        if result == "sent":
            counts["sent"] += 1
    if rows:
        out(f"[{datetime.now().isoformat(timespec='seconds')}] {len(rows)} queued: {counts}")
    return counts


def main():
    ap = argparse.ArgumentParser(description="Send queued alert digests as Discord DMs")
    ap.add_argument("--once", action="store_true", help="one pass, then exit")
    ap.add_argument("--dry-run", action="store_true", help="print the messages instead of sending (implies --once)")
    args = ap.parse_args()
    load_env()
    if not alerts_enabled() and not args.dry_run:
        sys.exit("Price alerts are switched off (ALERTS_ENABLED is not true in .env), so the bot has nothing to do.")
    token = os.getenv("DISCORD_BOT_TOKEN")
    if not token and not args.dry_run:
        sys.exit("DISCORD_BOT_TOKEN is not set in .env: the bot can't send anything.")
    signal.signal(signal.SIGTERM, lambda *_: STOP.update(now=True))   # systemctl stop: finish the current DM, then exit
    discord = Discord(token or "dry-run")
    print("Buynder alert bot started" + (" (dry run)" if args.dry_run else ""), flush=True)
    while not STOP["now"]:
        try:
            conn = db_connect()
            cur = conn.cursor(dictionary=True)
            if table_exists(cur, "alert_outbox"):
                one_pass(cur, conn, discord, dry_run=args.dry_run)
            elif args.once or args.dry_run:
                print("alert_outbox doesn't exist yet (migration 003 not run).")
            cur.close()
            conn.close()
        except Fatal as e:
            sys.exit(str(e))
        except Exception as e:                               # the database restarting, a network blip: try again next minute
            print("pass failed:", redact(f"{type(e).__name__}: {e}"), flush=True)
        if args.once or args.dry_run:
            break
        for _ in range(POLL_SECONDS):
            if STOP["now"]:
                break
            time.sleep(1)
    print("Buynder alert bot stopped", flush=True)


if __name__ == "__main__":
    os.umask(0o077)    # files this job writes are readable by their owner only
    main()
