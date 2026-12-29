#!/usr/bin/env python3
"""The nightly alert check: every active rule against today's honest price, then ONE digest per user per channel.

Prices: the honest Near Mint price in product_condition_prices (migration 001), which update_prices.py refreshes at
05:00 UTC. A price only counts if it had a real sale in the last 30 days (status ok or low) and was checked in the
last FRESH_HOURS hours. Anything else is skipped and the rule keeps waiting: we never alert on a stale price.

Delivery: each user's alert_settings (no row = 'both'). Discord needs a linked account; email needs the switch
(EMAIL_ALERTS_ENABLED=true, Phase 6). The digest goes into alert_outbox; alerts/discord_bot.py and
alerts/email_sender.py send it. The (user, channel, day) unique key means a second run can't send a second digest.

    venv/bin/python -m alerts.engine --dry-run     # show what would be queued; change nothing
    venv/bin/python -m alerts.engine               # cron, 06:00 UTC (after the 05:00 price update)
"""
import argparse
import json
import sys
from datetime import datetime, timedelta

from alerts.common import alerts_enabled, db_connect, email_enabled, load_env, new_token, redact, table_exists
from alerts.rules import SITE, describe, evaluate, keep_for_email

FRESH_HOURS = 30          # a price checked longer ago than this is stale: no alert on it

RULES_SQL = """
    SELECT a.id, a.user_id, a.rule, a.value, a.min_change, a.base_price, a.last_price,
           p.name, p.set_name, p.poketrace_id,
           nm.price AS price, nm.status AS price_status, nm.checked_at
    FROM price_alerts a
    JOIN products p ON p.id = a.product_id AND p.user_id = a.user_id
    LEFT JOIN product_condition_prices nm ON nm.product_id = p.id AND nm.card_condition = 'NEAR_MINT'
    WHERE a.active = 1
    ORDER BY a.user_id, a.id
"""
USERS_SQL = """
    SELECT u.id AS user_id, s.delivery, s.email_kind, s.email_min_pct, s.unsubscribe_token, d.discord_id
    FROM users u
    LEFT JOIN alert_settings s ON s.user_id = u.id
    LEFT JOIN discord_links d ON d.user_id = u.id
    WHERE u.id IN ({ids})
"""


def honest(row, now):
    """(price, reason): the price if it's honest and fresh, else None and why not."""
    if row["checked_at"] is None:
        return None, "not checked"
    if now - row["checked_at"] > timedelta(hours=FRESH_HOURS):
        return None, "stale"
    if row["price"] is None or row["price_status"] not in ("ok", "low"):
        return None, "no recent sales"
    return float(row["price"]), None


def run(cur, conn, now, dry_run=False, email_on=False, out=print):
    """One pass. Returns a summary dict (also used by the tests)."""
    if not table_exists(cur, "price_alerts"):
        out("price_alerts doesn't exist yet (migration 003 not run): nothing to check.")
        return {"checked": 0}
    if not table_exists(cur, "product_condition_prices"):
        out("No honest prices yet (migration 001 not run): no alerts are checked, so none can fire on a stale price.")
        return {"checked": 0, "no_prices": True}

    cur.execute(RULES_SQL)
    rows = cur.fetchall()
    events, skipped, updates = {}, {}, []
    for r in rows:
        price, why = honest(r, now)
        if price is None:
            skipped[why] = skipped.get(why, 0) + 1
            continue
        event, changes = evaluate(r, price)
        if event:
            changes.update(last_triggered_at=now, last_trigger_price=price)
            events.setdefault(r["user_id"], []).append({
                **event, "card": r["name"], "set": r["set_name"], "rule_text": describe(r["rule"], r["value"], r["min_change"]),
                "url": f"{SITE}/card/{r['poketrace_id']}" if r.get("poketrace_id") else f"{SITE}/alerts",
                "low_data": r["price_status"] == "low", "alert_id": r["id"]})
        updates.append((r["id"], changes))

    queued = {"discord": 0, "email": 0}
    undelivered = 0
    day = now.date()
    users = {}
    if events:
        cur.execute(USERS_SQL.format(ids=", ".join(["%s"] * len(events))), tuple(events))
        users = {u["user_id"]: u for u in cur.fetchall()}
    plan = []
    for uid, items in events.items():
        u = users.get(uid) or {}
        delivery = u.get("delivery") or "both"
        channels = []
        if delivery in ("discord", "both") and u.get("discord_id"):
            channels.append(("discord", items))
        if email_on and delivery in ("email", "both"):
            kept = keep_for_email(items, u.get("email_kind") or "both", u.get("email_min_pct") or 0)
            if kept:
                channels.append(("email", kept))
        if not channels:
            undelivered += 1
        plan.append((uid, u, channels))

    out(f"{len(rows)} active rules: {sum(len(v) for v in events.values())} fired for {len(events)} users, "
        f"{len(rows) - sum(skipped.values())} checked, skipped {skipped or 'none'}")
    if dry_run:
        for uid, _, channels in plan:
            out(f"  user {uid}: {', '.join(f'{c} ({len(i)} cards)' for c, i in channels) or 'no channel (off, Discord not linked, or email switched off)'}")
        return {"checked": len(rows) - sum(skipped.values()), "skipped": skipped, "events": events, "plan": plan, "dry_run": True}

    for alert_id, changes in updates:                 # remember today's price on every checked rule
        cols = ", ".join(f"{k} = %s" for k in changes)
        cur.execute(f"UPDATE price_alerts SET {cols}, last_checked_at = %s WHERE id = %s", (*changes.values(), now, alert_id))
    for uid, u, channels in plan:
        for channel, items in channels:
            if channel == "email" and not u.get("unsubscribe_token"):
                cur.execute("INSERT INTO alert_settings (user_id, unsubscribe_token) VALUES (%s, %s) "
                            "ON DUPLICATE KEY UPDATE user_id = user_id", (uid, new_token()))
            body = json.dumps([{k: v for k, v in it.items() if k != "alert_id"} for it in items], default=str)
            cur.execute("INSERT IGNORE INTO alert_outbox (user_id, channel, digest_date, body) VALUES (%s, %s, %s, %s)",
                        (uid, channel, day, body))
            queued[channel] += cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    conn.commit()
    out(f"Queued {queued['discord']} Discord and {queued['email']} email digests"
        f"{'' if email_on else ' (email is switched off)'}; {undelivered} users had alerts but no way to get them.")
    return {"checked": len(rows) - sum(skipped.values()), "skipped": skipped, "events": events, "queued": queued,
            "undelivered": undelivered}


def main():
    ap = argparse.ArgumentParser(description="Check price alert rules and queue one digest per user")
    ap.add_argument("--dry-run", action="store_true", help="show what would be queued; change nothing")
    args = ap.parse_args()
    load_env()
    if not alerts_enabled() and not args.dry_run:
        print("Price alerts are switched off (ALERTS_ENABLED is not true in .env). Nothing checked.")
        return
    conn = db_connect()
    cur = conn.cursor(dictionary=True)
    try:
        print(f"[{datetime.now().isoformat(timespec='seconds')}] alert check{' (dry run)' if args.dry_run else ''}")
        run(cur, conn, datetime.now(), dry_run=args.dry_run, email_on=email_enabled())
    except Exception as e:
        print("alert check failed:", redact(f"{type(e).__name__}: {e}"))
        sys.exit(1)
    finally:
        cur.close()
        conn.close()


if __name__ == "__main__":
    main()
