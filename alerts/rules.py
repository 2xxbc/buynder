"""Price alert rules and digest text. Plain functions (no database, no network), shared by app.py (checking what
people type), alerts/engine.py (the nightly check) and the two senders (Discord bot, email).

The four rules:
  drop_pct  "drops 10%":   the price fell at least 10% since the base price (the price when you set it, then
  rise_pct  "rises 15%":   the price at the last alert, so it fires again for the NEXT 10%, not every day after)
  below     "below $10":   the price crossed from above $10 to $10 or less since the last check
  above     "above $100":  the price crossed from below $100 to $100 or more since the last check
Optional for the % rules: min_change, a $ amount the price must also have moved ("drops 10%, at least $2"), so a
$0.50 card doesn't alert on every 5-cent wiggle.
"""
from datetime import date

RULES = ("drop_pct", "rise_pct", "below", "above")
PCT_RULES = ("drop_pct", "rise_pct")
MAX_ACTIVE = 25                    # rules per user
DISCORD_LIMIT = 2000               # characters per Discord message
SITE = "https://buyndermarket.com"


def validate_rule(rule, value, min_change=None):
    """What people type on the card page -> ({rule, value, min_change}, None) or (None, error message)."""
    if rule not in RULES:
        return None, "Choose a rule: drops by %, rises by %, falls below $ or rises above $."
    try:
        value = round(float(value), 2)
    except (TypeError, ValueError):
        return None, "Enter a number."
    if value != value:                                    # NaN
        return None, "Enter a number."
    if rule == "drop_pct" and not 0 < value <= 95:
        return None, "A drop is between 0.01% and 95%."
    if rule == "rise_pct" and not 0 < value <= 1000:
        return None, "A rise is between 0.01% and 1,000%."
    if rule in ("below", "above") and not 0 < value < 10_000_000:
        return None, "Enter a price above $0."
    if rule not in PCT_RULES or min_change in (None, ""):
        min_change = None                                 # only % rules have a minimum $ change
    else:
        try:
            min_change = round(float(min_change), 2)
        except (TypeError, ValueError):
            return None, "The minimum change is a dollar amount, like 2.00."
        if min_change != min_change or not 0 <= min_change < 1_000_000:
            return None, "The minimum change is a dollar amount, like 2.00."
        min_change = min_change or None                   # $0 = no minimum
    return {"rule": rule, "value": value, "min_change": min_change}, None


def describe(rule, value, min_change=None):
    """'drops 10%', 'rises 15% (at least $2.00)', 'below $10.00', 'above $100.00'."""
    value = float(value)
    if rule in PCT_RULES:
        text = f"{'drops' if rule == 'drop_pct' else 'rises'} {value:g}%"
        return text + (f" (at least ${float(min_change):,.2f})" if min_change else "")
    return f"{'below' if rule == 'below' else 'above'} ${value:,.2f}"


def evaluate(alert, price):
    """Check one rule against today's honest price.
    alert: {rule, value, min_change, base_price, last_price}. Returns (event or None, column updates).
    An event is {old, new, pct}. The updates always remember today's price; a % rule's base moves to the
    alert price after it fires (and is set on the first look if it was missing)."""
    rule, value = alert["rule"], float(alert["value"])
    updates = {"last_price": price}
    if rule in PCT_RULES:
        base = float(alert["base_price"]) if alert.get("base_price") is not None else None
        if not base or base <= 0:
            updates["base_price"] = price                 # nothing to measure from yet: start here
            return None, updates
        change = price - base
        pct = change / base * 100
        hit = pct <= -value if rule == "drop_pct" else pct >= value
        min_change = float(alert["min_change"]) if alert.get("min_change") is not None else 0
        if hit and abs(change) >= min_change:
            updates["base_price"] = price                 # the next alert needs another full step from here
            return {"old": base, "new": price, "pct": round(pct, 1)}, updates
        return None, updates
    last = float(alert["last_price"]) if alert.get("last_price") is not None else None
    if last is None:
        return None, updates                              # first look: remember the price, fire on a later crossing
    crossed = (price <= value < last) if rule == "below" else (last < value <= price)
    if crossed:
        return {"old": last, "new": price, "pct": round((price - last) / last * 100, 1) if last else 0.0}, updates
    return None, updates


def direction(item):
    return "drop" if item["new"] < item["old"] else "rise"


def keep_for_email(items, email_kind="both", email_min_pct=0):
    """Email settings: only drops, only rises, or both; and leave out moves smaller than the minimum %."""
    out = []
    for it in items:
        if email_kind == "drops" and direction(it) != "drop":
            continue
        if email_kind == "rises" and direction(it) != "rise":
            continue
        if abs(it["pct"]) < float(email_min_pct or 0):
            continue
        out.append(it)
    return out


def _line(it):
    arrow = "📉" if direction(it) == "drop" else "📈"
    sign = "−" if it["pct"] < 0 else "+"
    few = " (few sales)" if it.get("low_data") else ""
    where = f" ({it['set']})" if it.get("set") else ""
    return (f"{arrow} **{it['card']}**{where}: ${it['old']:,.2f} → ${it['new']:,.2f} ({sign}{abs(it['pct']):g}%){few}. "
            f"Your rule: {it['rule_text']}. <{it['url']}>")


def discord_message(items, day):
    """One DM for the day. Cut by whole lines to stay under Discord's 2,000 characters."""
    head = f"**Your Buynder price alerts, {day:%a %b} {day.day}**"
    tail = f"Change or stop these alerts: <{SITE}/alerts>"
    lines, size = [head], len(head) + len(tail) + 2
    for i, it in enumerate(items):
        line = _line(it)
        more = f"…and {len(items) - i} more on <{SITE}/alerts>"
        if size + len(line) + 1 + len(more) + 1 > DISCORD_LIMIT:
            lines.append(more)
            break
        lines.append(line)
        size += len(line) + 1
    return "\n".join(lines + [tail])


def email_message(items, day, unsubscribe_url):
    """(subject, plain text, html) for one daily email. Every email has the one-click unsubscribe link."""
    from html import escape
    n = len(items)
    subject = f"{n} price alert{'s' if n != 1 else ''} for {day:%b} {day.day}"
    text_lines, rows = [], []
    for it in items:
        sign = "-" if it["pct"] < 0 else "+"
        few = " (few sales)" if it.get("low_data") else ""
        where = f" ({it['set']})" if it.get("set") else ""
        text_lines.append(f"{it['card']}{where}: ${it['old']:,.2f} -> ${it['new']:,.2f} ({sign}{abs(it['pct']):g}%){few}. "
                          f"Your rule: {it['rule_text']}. {it['url']}")
        rows.append(f"<tr><td style=\"padding:6px 0\"><a href=\"{escape(it['url'])}\">{escape(it['card'])}</a>"
                    f"<br><span style=\"color:#666\">{escape(it.get('set') or '')}</span></td>"
                    f"<td style=\"padding:6px 12px;white-space:nowrap\">${it['old']:,.2f} &rarr; ${it['new']:,.2f} "
                    f"({sign}{abs(it['pct']):g}%){escape(few)}</td></tr>")
    text = ("Your Buynder price alerts\n\n" + "\n".join(text_lines)
            + f"\n\nChange your alerts: {SITE}/alerts\nUnsubscribe from alert emails: {unsubscribe_url}\n")
    html = ("<p>Your Buynder price alerts</p><table>" + "".join(rows) + "</table>"
            f"<p><a href=\"{SITE}/alerts\">Change your alerts</a> · "
            f"<a href=\"{escape(unsubscribe_url)}\">Unsubscribe from alert emails</a></p>")
    return subject, text, html


def today():
    return date.today()
