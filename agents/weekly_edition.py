#!/usr/bin/env python3
"""weekly_edition: the Saturday article. Five biggest gainers and five biggest drops of the week, with the words
written from our own numbers (agents/weekly_text.py). No AI service, no outside requests, no database writes.

How it works
  1. Today's prices come from market_cards (read-only). A week ago comes from a saved snapshot: every run saves one
     (data/weekly/snapshots/<date>.json.gz), and the first run can read the nightly backup of 7 days earlier
     (--baseline-dump backups/pokemarket-YYYY-MM-DD.sql.gz).
  2. pick() applies the rules below. Nothing is published unless the data is fresh and a baseline exists.
  3. The edition is saved as data/weekly/editions/<Saturday's date>.json. A second run for the same week does nothing.
  4. The owner gets a Discord DM with the link (or a DM saying why nothing was published).

The rules (all numbers in RULES; a thin market makes fake spikes, so we are strict):
  min price $5 now and a week ago; at least 6 sales this week and 30 ever; at least a 8% move;
  today's price within 60% of its 7-day average (not a one-day spike); price within 35% of TCGplayer's own price when we
  have it, and a move over 100% needs that TCGplayer price to agree; one printing per card (the one with most sales);
  at most 2 cards per set per list; a card that was in last week's edition only returns with a new move of 20% or more.

    venv/bin/python agents/weekly_edition.py --dry-run                 # real data, saves and sends nothing
    venv/bin/python agents/weekly_edition.py                           # the Saturday run (cron)
    venv/bin/python agents/weekly_edition.py --baseline-dump backups/pokemarket-2026-12-19.sql.gz   # first run only
    venv/bin/python agents/weekly_edition.py --simulate backups/A.sql.gz backups/B.sql.gz [--previous C.sql.gz]
"""
import argparse
import gzip
import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import weekly_text  # noqa: E402

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEEKLY_DIR = os.environ.get("WEEKLY_DIR") or os.path.join(REPO, "data", "weekly")
SITE = "https://buyndermarket.com"

RULES = {
    "min_price": 5.00,            # now and a week ago
    "min_week_sales": 6,          # sales counted this week (lifetime count now minus a week ago)
    "min_lifetime_sales": 30,
    "min_move_pct": 8.0,
    "spike_vs_7d_pct": 60.0,      # today's price may be at most this far from its 7-day average
    "tcg_tolerance": 0.35,        # our price within 35% of TCGplayer's market price
    "big_move_pct": 100.0,        # a move this big must be confirmed by a TCGplayer price
    "max_per_set": 2,
    "repeat_min_pct": 20.0,       # a card that was in last week's edition needs a move this big to come back
    "per_list": 5,
    "fresh_hours": 36,            # newest sweep must be younger than this
    "fresh_share": 0.90,          # share of cards synced in the last 2 days
    "baseline_days": (5, 9),      # the snapshot we compare with must be this many days old
    "min_total": 3,               # fewer cards than this in all: don't publish
}

COLUMNS = ["poketrace_id", "name", "set_slug", "set_name", "card_number", "rarity", "image_url", "avg", "avg1d", "avg7d",
           "avg30d", "median7d", "sale_count", "trend", "last_synced", "image_ok", "image_checked", "tcgplayer_id",
           "tcgplayer_match", "variant"]


# ---------------------------------------------------------------- reading rows
def f(x):
    return None if x is None else float(x)


def from_db(cur):
    cur.execute("SELECT poketrace_id, name, set_slug, set_name, card_number, rarity, image_url, avg, avg7d, avg30d, "
                "sale_count, last_synced, tcgplayer_id, variant FROM market_cards")
    rows = {}
    for r in cur.fetchall():
        rows[r["poketrace_id"]] = {**r, "avg": f(r["avg"]), "avg7d": f(r["avg7d"]), "avg30d": f(r["avg30d"])}
    cur.execute("SELECT tcg_product_id, sub_type, market_price FROM tcgplayer_prices WHERE market_price IS NOT NULL")
    tcg = {(r["tcg_product_id"], r["sub_type"]): float(r["market_price"]) for r in cur.fetchall()}
    return rows, tcg


TOKEN = re.compile(r"'((?:[^'\\]|\\.|'')*)'|(NULL)|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)|(\()|(\))|(,)|(;)")
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "0": "\0", "Z": "\x1a", "b": "\b"}


def unescape(s):
    return re.sub(r"\\(.)|''", lambda m: "'" if m.group(0) == "''" else ESCAPES.get(m.group(1), m.group(1)), s)


def parse_values(text):
    """Rows of an extended INSERT ... VALUES (...),(...); as lists of python values."""
    row, rows = None, []
    for m in TOKEN.finditer(text):
        string, null, number, open_, close, comma, end = m.groups()
        if open_:
            row = []
        elif close:
            rows.append(row)
            row = None
        elif row is not None and not comma:
            row.append(unescape(string) if string is not None else None if null else float(number) if ("." in number or "e" in number.lower()) else int(number))
        if end:
            break
    return rows


def from_dump(path):
    """market_cards and tcgplayer_prices out of a nightly backup (.sql or .sql.gz). Read-only, nothing is restored."""
    opener = gzip.open if path.endswith(".gz") else open
    cards, tcg = {}, {}
    with opener(path, "rt", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if line.startswith("INSERT INTO `market_cards` VALUES "):
                for v in parse_values(line[len("INSERT INTO `market_cards` VALUES "):]):
                    r = dict(zip(COLUMNS, v))
                    cards[r["poketrace_id"]] = {k: r[k] for k in ("poketrace_id", "name", "set_slug", "set_name", "card_number", "rarity",
                                                                    "image_url", "avg", "avg7d", "avg30d", "sale_count", "last_synced",
                                                                    "tcgplayer_id", "variant")}
            elif line.startswith("INSERT INTO `tcgplayer_prices` VALUES "):
                for v in parse_values(line[len("INSERT INTO `tcgplayer_prices` VALUES "):]):
                    if v[6] is not None:                       # tcg_product_id, sub_type, group_id, low, mid, high, market ...
                        tcg[(v[0], v[1])] = float(v[6])
    for r in cards.values():
        if isinstance(r["last_synced"], str):
            r["last_synced"] = datetime.strptime(r["last_synced"], "%Y-%m-%d %H:%M:%S")
    return cards, tcg


# ---------------------------------------------------------------- snapshots (price + lifetime sales, per card)
def snapshot_of(rows):
    return {cid: [r["avg"], r["sale_count"] or 0] for cid, r in rows.items() if r["avg"]}


def save_snapshot(day, rows):
    d = os.path.join(WEEKLY_DIR, "snapshots")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{day}.json.gz")
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        json.dump(snapshot_of(rows), fh, separators=(",", ":"))
    os.replace(tmp, path)
    return path


def load_snapshot(day):
    path = os.path.join(WEEKLY_DIR, "snapshots", f"{day}.json.gz")
    if not os.path.exists(path):
        return None
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def find_baseline(today, lo, hi):
    """The saved snapshot that is between lo and hi days old (closest to 7 days). Returns (date, snapshot) or (None, None)."""
    best = None
    for age in range(lo, hi + 1):
        day = (today - timedelta(days=age)).isoformat()
        snap = load_snapshot(day)
        if snap is not None and (best is None or abs(age - 7) < abs(best[0] - 7)):
            best = (age, day, snap)
    return (best[1], best[2]) if best else (None, None)


# ---------------------------------------------------------------- picking
def card_key(r):
    """One card, whatever its printing: set + number + name without a '(...)' tag."""
    number = (r["card_number"] or "").split("/")[0].strip().lstrip("0") or (r["card_number"] or "")
    name = re.sub(r"\s*\([^)]*\)\s*$", "", (r["name"] or "").lower()).strip()
    return (r["set_slug"], number, name)


def tcg_price(r, tcg):
    """TCGplayer's market price for this card's own printing (same rule as tcg_prices.py), or None."""
    if not r.get("tcgplayer_id") or not r.get("variant"):
        return None
    return tcg.get((r["tcgplayer_id"], r["variant"].replace("_", " ")))


def reject_reason(r, before, tcg, rules=RULES):
    """None when the card qualifies, else a short reason (used by tests and the dry-run summary)."""
    now = r["avg"]
    if not now or not before or not before[0]:
        return "no price"
    then, sales0 = before
    if now < rules["min_price"] or then < rules["min_price"]:
        return "price under the minimum"
    week_sales = (r["sale_count"] or 0) - (sales0 or 0)
    if week_sales < rules["min_week_sales"]:
        return "too few sales this week"
    if (r["sale_count"] or 0) < rules["min_lifetime_sales"]:
        return "too few sales ever"
    move = (now - then) / then * 100
    if abs(move) < rules["min_move_pct"]:
        return "move too small"
    a7 = r.get("avg7d")
    if not a7 or abs(now - a7) / a7 * 100 > rules["spike_vs_7d_pct"]:
        return "one-day spike versus the 7-day average"
    t = tcg_price(r, tcg)
    if t:
        if abs(now - t) / t > rules["tcg_tolerance"]:
            return "disagrees with TCGplayer's price"
    elif abs(move) > rules["big_move_pct"]:
        return "huge move with no TCGplayer price to confirm it"
    return None


def pick(now_rows, tcg, before_snap, previous_ids=(), previous_keys=(), rules=RULES):
    """Returns (gainers, drops, stats). Pure function: no I/O."""
    reasons = {}
    cands = []
    for cid, r in now_rows.items():
        before = before_snap.get(cid)
        why = reject_reason(r, before, tcg, rules) if before else "no price a week ago"
        if why:
            reasons[why] = reasons.get(why, 0) + 1
            continue
        then, sales0 = before
        change = (r["avg"] - then) / then * 100
        cands.append({"id": cid, "row": r, "price_before": then, "price_now": r["avg"], "change_pct": change,
                      "sales_week": (r["sale_count"] or 0) - (sales0 or 0), "key": card_key(r)})
    stats = {"considered": len(now_rows), "qualified": len(cands), "rejected": dict(sorted(reasons.items(), key=lambda kv: -kv[1]))}

    # one printing per card: keep the one with the most sales this week
    best = {}
    for c in cands:
        cur = best.get(c["key"])
        if cur is None or (c["sales_week"], abs(c["change_pct"])) > (cur["sales_week"], abs(cur["change_pct"])):
            best[c["key"]] = c
    stats["after_one_printing"] = len(best)
    # no repeats from last week unless the move is new and big
    repeats = 0
    pool = []
    for c in best.values():
        if (c["id"] in previous_ids or c["key"] in previous_keys) and abs(c["change_pct"]) < rules["repeat_min_pct"]:
            repeats += 1
            continue
        pool.append(c)
    stats["skipped_repeats"] = repeats

    def top(sign):
        chosen, per_set = [], {}
        for c in sorted((c for c in pool if c["change_pct"] * sign > 0), key=lambda c: (-abs(c["change_pct"]), c["id"])):
            s = c["row"]["set_slug"]
            if per_set.get(s, 0) >= rules["max_per_set"]:
                continue
            per_set[s] = per_set.get(s, 0) + 1
            chosen.append(c)
            if len(chosen) == rules["per_list"]:
                break
        return chosen
    return top(+1), top(-1), stats


# ---------------------------------------------------------------- building an edition
def nice_day(d):
    return f"{d.strftime('%b')} {d.day}"


def entry(c, kind, week):
    r = c["row"]
    item = {"id": c["id"], "name": r["name"], "set_name": r["set_name"], "set_slug": r["set_slug"], "number": r["card_number"],
            "rarity": r["rarity"], "variant": (r.get("variant") or "").replace("_", " ") or None, "image_url": r["image_url"],
            "price_now": round(c["price_now"], 2), "price_before": round(c["price_before"], 2),
            "change_pct": round(c["change_pct"], 1), "change_usd": round(c["price_now"] - c["price_before"], 2),
            "sales_week": c["sales_week"], "avg30d": r.get("avg30d"), "kind": kind}
    item["text"] = weekly_text.card_text(item, kind, week)
    return item


def build_edition(week_end, window_from, gainers, drops, stats, generated_at):
    week = week_end.isoformat()
    ed = {"slug": week, "week_end": week, "generated_at": generated_at,
          "gainers": [entry(c, "gain", week) for c in gainers], "drops": [entry(c, "drop", week) for c in drops]}
    ed["stats"] = {"considered": stats["considered"], "qualified": stats["qualified"],
                   "window_from": nice_day(window_from), "window_to": nice_day(week_end), "window_from_date": window_from.isoformat()}
    ed["title"] = weekly_text.title(ed["stats"]["window_from"], ed["stats"]["window_to"])
    ed["description"] = weekly_text.description(len(ed["gainers"]), len(ed["drops"]))
    ed["intro"] = weekly_text.intro(ed)
    ed["disclaimer"] = weekly_text.DISCLAIMER
    return ed


def save_edition(ed):
    d = os.path.join(WEEKLY_DIR, "editions")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, ed["slug"] + ".json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(ed, fh, indent=1, ensure_ascii=False)
    os.replace(tmp, path)
    return path


def previous_edition(before_slug):
    d = os.path.join(WEEKLY_DIR, "editions")
    if not os.path.isdir(d):
        return None
    older = sorted(n for n in os.listdir(d) if n.endswith(".json") and n[:-5] < before_slug)
    if not older:
        return None
    with open(os.path.join(d, older[-1]), encoding="utf-8") as fh:
        return json.load(fh)


def readable(ed):
    """Plain text/markdown copy for reading before approving."""
    out = [f"# {ed['title']}", "", *ed["intro"], ""]
    for label, items in (("Biggest gainers", ed["gainers"]), ("Biggest drops", ed["drops"])):
        out += [f"## {label}", ""]
        if not items:
            out += ["Nothing passed our checks this week.", ""]
        for i, c in enumerate(items, 1):
            tag = f"{c['set_name']} {c['number'] or ''}".strip() + (f", {c['rarity']}" if c["rarity"] else "") + (f", {c['variant']}" if c["variant"] else "")
            out += [f"### {i}. {c['name']} ({tag})",
                    f"Now {weekly_text.money(c['price_now'])}, a week ago {weekly_text.money(c['price_before'])}, "
                    f"{'+' if c['change_pct'] >= 0 else '-'}{abs(c['change_pct']):.1f}%, {c['sales_week']} sales this week.", "", c["text"], ""]
    out += ["---", ed["disclaimer"], ""]
    return "\n".join(out)


# ---------------------------------------------------------------- checks before publishing
def newest_saturday_on_or_before(d):
    return d - timedelta(days=(d.weekday() - 5) % 7)


def freshness_problem(rows, now, rules=RULES):
    stamps = [r["last_synced"] for r in rows.values() if r.get("last_synced")]
    if not stamps:
        return "the price table is empty"
    newest = max(stamps)
    age_h = (now - newest).total_seconds() / 3600
    if age_h > rules["fresh_hours"]:
        return f"the newest price update is {age_h:.0f} hours old (the nightly sweep may have failed)"
    recent = sum(1 for s in stamps if (now - s).total_seconds() < 2 * 86400)
    if recent / len(rows) < rules["fresh_share"]:
        return f"only {recent / len(rows):.0%} of the cards were updated in the last 2 days (the sweep may not have finished)"
    return None


def notify(text, dry_run):
    if dry_run:
        print("[DM, not sent]", text)
        return
    subprocess.run([sys.executable, os.path.join(REPO, "scripts", "discord-approve.py"), "--notify", text],
                   check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--dry-run", action="store_true", help="real data; nothing saved or sent")
    ap.add_argument("--force", action="store_true", help="replace an edition that already exists for this week")
    ap.add_argument("--week-end", help="the Saturday to publish for (YYYY-MM-DD); default: the latest Saturday")
    ap.add_argument("--baseline-dump", help="a nightly backup from about a week ago, used when no snapshot exists yet")
    ap.add_argument("--simulate", nargs=2, metavar=("BEFORE_DUMP", "NOW_DUMP"), help="what the edition would have been: two backups, nothing else touched")
    ap.add_argument("--previous", help="with --simulate: the backup one more week back, to apply the no-repeat rule")
    ap.add_argument("--out", help="with --simulate: write the readable copy to this file")
    args = ap.parse_args()

    if args.simulate:
        before_rows, _ = from_dump(args.simulate[0])
        now_rows, tcg = from_dump(args.simulate[1])
        stamp = max(r["last_synced"] for r in now_rows.values())
        end = newest_saturday_on_or_before(stamp.date())
        prev_ids, prev_keys = set(), set()
        if args.previous:
            pb, _ = from_dump(args.previous)
            # last week's edition = what the same rules picked one week earlier
            g, d, _s = pick(before_rows, tcg, snapshot_of(pb))
            prev_ids = {c["id"] for c in g + d}
            prev_keys = {c["key"] for c in g + d}
        g, d, stats = pick(now_rows, tcg, snapshot_of(before_rows), prev_ids, prev_keys)
        ed = build_edition(end, end - timedelta(days=7), g, d, stats, stamp.isoformat())
        text = readable(ed) + "\n\n(rejected: " + json.dumps(stats["rejected"]) + f"; repeats skipped: {stats['skipped_repeats']})\n"
        if args.out:
            with open(args.out, "w", encoding="utf-8") as fh:
                fh.write(text)
        print(text)
        return 0

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from common import db_connect, load_env
    load_env()
    now = datetime.now()
    today = now.date()
    week_end = date.fromisoformat(args.week_end) if args.week_end else newest_saturday_on_or_before(today)
    slug = week_end.isoformat()
    edition_path = os.path.join(WEEKLY_DIR, "editions", slug + ".json")
    if os.path.exists(edition_path) and not args.force:
        print(f"Edition {slug} already exists; nothing to do.")
        return 0

    conn = db_connect()
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute("START TRANSACTION READ ONLY")
        rows, tcg = from_db(cur)
        cur.execute("SELECT NOW() AS now")
        db_now = cur.fetchone()["now"]
        cur.execute("ROLLBACK")
    finally:
        conn.close()

    return publish(rows, tcg, db_now, today, week_end, args)


def publish(rows, tcg, db_now, today, week_end, args, notify_fn=None):
    """Checks, picks, saves, tells the owner. Returns 0 when an edition was saved (or a dry run worked), 1 when nothing was published."""
    notify_fn = notify_fn or notify
    slug = week_end.isoformat()
    if os.path.exists(os.path.join(WEEKLY_DIR, "editions", slug + ".json")) and not args.force:
        print(f"Edition {slug} already exists; nothing to do.")        # a second run for the same week never duplicates
        return 0
    problem = freshness_problem(rows, db_now)
    if problem:
        notify_fn(f"Weekly edition {slug} NOT published: {problem}. I will not publish old prices. Run it again once the sweep is healthy.", args.dry_run)
        return 1

    base_day, base = find_baseline(today, *RULES["baseline_days"])
    if base is None and args.baseline_dump:
        dump_rows, _ = from_dump(args.baseline_dump)
        base = snapshot_of(dump_rows)
        m = re.search(r"(\d{4}-\d{2}-\d{2})", os.path.basename(args.baseline_dump))
        base_day = m.group(1) if m else (today - timedelta(days=7)).isoformat()
        if not args.dry_run:
            save_snapshot(base_day, dump_rows)
    if base is None:
        if not args.dry_run:
            save_snapshot(today.isoformat(), rows)
        notify_fn(f"Weekly edition {slug} NOT published: there is no saved price list from about a week ago to compare with. "
               "I saved today's, so next Saturday will work.", args.dry_run)
        return 1

    prev = previous_edition(slug)
    prev_ids = {c["id"] for c in (prev["gainers"] + prev["drops"])} if prev else set()
    prev_keys = {card_key({"set_slug": c["set_slug"], "card_number": c["number"], "name": c["name"]}) for c in (prev["gainers"] + prev["drops"])} if prev else set()
    g, d, stats = pick(rows, tcg, base, prev_ids, prev_keys)
    if len(g) + len(d) < RULES["min_total"]:
        notify_fn(f"Weekly edition {slug} NOT published: only {len(g) + len(d)} cards passed the checks this week "
               f"({stats['qualified']} qualified out of {stats['considered']:,}).", args.dry_run)
        if not args.dry_run:
            save_snapshot(today.isoformat(), rows)
        return 1

    ed = build_edition(week_end, date.fromisoformat(base_day), g, d, stats, db_now.isoformat())
    print(readable(ed))
    print("rejected:", json.dumps(stats["rejected"]), "| repeats skipped:", stats["skipped_repeats"])
    if args.dry_run:
        return 0
    save_snapshot(today.isoformat(), rows)
    path = save_edition(ed)
    print("saved", path)
    notify_fn(f"The weekly article for {ed['stats']['window_from']} to {ed['stats']['window_to']} is ready: {len(ed['gainers'])} gainers, "
           f"{len(ed['drops'])} drops. Once the site is shipped it is at {SITE}/weekly/{slug}", False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
