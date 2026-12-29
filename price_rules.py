"""Honest price rules, shared by app.py (card page, collection values) and update_prices.py (5 AM job).

Moved here unchanged from app.py, so both judge a price the same way:
  ok    10+ sales in the last 30 days
  low   1-9 sales: the price is shown, marked "Low data"
  none  0 sales: no price (TCGplayer keeps re-publishing its last price every day; we never show that)
"""
import re
from datetime import timedelta

CONDITION_KEYS = ["NEAR_MINT", "LIGHTLY_PLAYED", "MODERATELY_PLAYED", "HEAVILY_PLAYED", "DAMAGED"]
LOW_DATA_SALES = 10
SALES_WINDOW_DAYS = 30
SALES_KEPT = 30               # daily sale points kept per condition in a summary (the card page shows 10)


SOURCE_LABELS = {"tcgplayer": "TCGplayer", "ebay": "eBay"}
SOURCE_ORDER = ["tcgplayer", "ebay"]   # which site's price we show first when both have recent sales


def condition_summary(detail, histories, today, unloaded=()):
    """detail: PokeTrace /cards/<id> data. histories: {condition: [daily points, newest first]} or {} when
    the history calls were skipped (budget guard). Returns {condition: {...}}.

    The shown price comes from the first site in SOURCE_ORDER that had a sale in the last 30 days, and is
    always labelled with that site. A site's price with no sale behind it in 30 days is a carried-forward
    number (TCGplayer kept Absol 96/95's Near mint at $164.98 from June to October), so it's never shown."""
    cutoff = (today - timedelta(days=SALES_WINDOW_DAYS)).isoformat()
    prices = detail.get("prices") or {}
    out = {}
    for cond in CONDITION_KEYS:
        if cond in unloaded:
            # The history call for this condition did not finish (time limit, error). We know NOTHING about its sales, so it
            # is marked "not loaded": never "no recent sales", never a price we can't back up.
            out[cond] = {"price": None, "source": None, "status": None, "loaded": False, "sales_30d": None, "sales_30d_by_source": {},
                         "last_sale": None, "history_from": None, "sales": []}
            continue
        points = histories.get(cond)
        if points is None:
            # Counts unavailable (budget guard): show TCGplayer's price, status unknown, unless PokeTrace says
            # it hasn't been refreshed in 30+ days. (A price can be refreshed daily with no sales behind it;
            # without the history we can't see that, which is why the page says "sale count unavailable".)
            tcg = (prices.get("tcgplayer") or {}).get(cond) or {}
            fresh = (tcg.get("lastUpdated") or "")[:10] >= cutoff
            out[cond] = {"price": tcg.get("avg") if fresh else None,
                         "source": "TCGplayer" if fresh and tcg.get("avg") is not None else None,
                         "status": None if fresh else "none", "sales_30d": None, "sales_30d_by_source": {},
                         "last_sale": None, "history_from": None, "sales": []}
            continue

        with_sales = [p for p in points if (p.get("saleCount") or 0) > 0]
        by_source = {}
        for p in with_sales:
            if (p.get("date") or "") >= cutoff:
                by_source[p.get("source")] = by_source.get(p.get("source"), 0) + p["saleCount"]

        source = next((src for src in SOURCE_ORDER
                       if by_source.get(src) and ((prices.get(src) or {}).get(cond) or {}).get("avg") is not None), None)
        n = by_source.get(source, 0) if source else 0
        last = with_sales[0] if with_sales else None  # history is newest first
        out[cond] = {
            "price": ((prices.get(source) or {}).get(cond) or {}).get("avg") if source else None,
            "source": SOURCE_LABELS.get(source, source),
            "status": "none" if not source else ("ok" if n >= LOW_DATA_SALES else "low"),
            "sales_30d": n,
            "sales_30d_by_source": {SOURCE_LABELS.get(k, k): v for k, v in by_source.items()},
            # The most recent real sale on any site: low/high are actual sale prices ("avg" is smoothed)
            "last_sale": {"date": last.get("date"), "source": SOURCE_LABELS.get(last.get("source"), last.get("source")),
                          "low": last.get("low"), "high": last.get("high"), "count": last.get("saleCount")} if last else None,
            # How far back the history we fetched goes, so "no sale since at least <date>" can be said honestly
            "history_from": points[-1].get("date") if points else None,
            # newest 30 days with sales (the card page shows the first 10; the LP+/LP- price needs more to find five sales on ONE site)
            "sales": [{"date": p.get("date"), "sale_count": p.get("saleCount"), "low": p.get("low"),
                       "high": p.get("high"), "source": p.get("source")} for p in with_sales[:SALES_KEPT]],
        }
    return out


GRADERS = ["PSA", "CGC", "BGS", "TAG", "ACE", "SGC"]   # shown in this order; others after


def graded_summary(detail, today):
    """Graded prices (PSA 10, CGC 9.5, ...) from the card detail we already fetch: 0 extra requests.
    PokeTrace reports graded sales under eBay. For eBay, lastUpdated is the date of the last sale
    (checked against the sales history 4 times out of 4), so it's our "last sold". There is no 30-day
    count per grade without one more request per grade, so the count shown is PokeTrace's lifetime
    total (it says it's approximate). Same honesty rules as conditions: a grade with no sale in 30 days
    shows "No recent sales" (with its last sale), and fewer than 10 sales ever is "Low data"."""
    cutoff = (today - timedelta(days=SALES_WINDOW_DAYS)).isoformat()
    out = []
    for source, block in (detail.get("prices") or {}).items():
        for key, p in (block or {}).items():
            company, _, grade = key.partition("_")
            # A grade is a grading company plus a number ("PSA_10", "CGC_9_5"); "NEAR_MINT" is a condition
            if not company.isalpha() or not re.fullmatch(r"\d{1,2}(_5)?", grade) or not isinstance(p, dict) or p.get("avg") is None:
                continue
            last = (p.get("lastUpdated") or "")[:10] or None
            n = p.get("saleCount") or 0
            recent = bool(last) and last >= cutoff
            out.append({
                "key": key, "company": company, "grade": grade.replace("_", "."),
                "source": SOURCE_LABELS.get(source, source),
                "price": p["avg"] if recent else None,
                "last_sold": last, "last_price": p["avg"],
                "sales_ever": n, "approx": bool(p.get("approxSaleCount")),
                "status": "none" if not recent else ("low" if n < LOW_DATA_SALES else "ok"),
            })
    rank = {c: i for i, c in enumerate(GRADERS)}
    out.sort(key=lambda g: (rank.get(g["company"], len(GRADERS)), g["company"], -float(g["grade"])))
    return out


# ---- Stored per-condition prices (migration 001_condition_prices.sql) ----
# Collection, Portfolio, P&L and shared collections read these rows instead of calling PokeTrace.
CHECK_MAX_DAYS = 3    # a row checked longer ago than this counts as "not checked" (e.g. the 5 AM job stopped)


def store_condition_rows(cursor, product_id, summary, conditions):
    """Save condition_summary() results for the given conditions of one saved card.
    Only pass conditions whose history was really fetched: a failed request is not "no sales"."""
    rows = []
    for cond in conditions:
        e = summary.get(cond) or {}
        last = e.get("last_sale") or {}
        rows.append((product_id, cond, e.get("price"), e.get("source"), e.get("status"),
                     e.get("sales_30d"), (last.get("date") or "")[:10] or None))
    if rows:
        cursor.executemany(
            "INSERT INTO product_condition_prices "
            "(product_id, card_condition, price, source, status, sales_30d, last_sale_date, checked_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, NOW()) "
            "ON DUPLICATE KEY UPDATE price = VALUES(price), source = VALUES(source), status = VALUES(status), "
            "sales_30d = VALUES(sales_30d), last_sale_date = VALUES(last_sale_date), checked_at = NOW()",
            rows)
    return len(rows)


# ---- LP+ and LP- (feature/lp-plus-minus-pick, migration 017) ----
# A person can pick "Lightly played plus" or "minus" by hand. Only Lightly played gets signs. Grade check never picks one.
#   LP+ = halfway between (the last 5 Near mint sales' average) and (the last 5 Lightly played sales' average)
#   LP- = halfway between (the last 5 Lightly played sales' average) and (the last 5 Moderately played sales' average)
# PokeTrace gives one point per day and site (saleCount, low, high), not single sales. So: walk from the newest day back until 5 sales are
# counted; a day with several sales counts that many times, each valued at the middle of that day's low and high (never "avg", which is
# smoothed); of the last day only as many as are needed. Only sales from the last 90 days count.
# Honest fallbacks (never a made-up number): if a side has no sale, a history did not load, or the two averages are the wrong way round,
# the price is the plain Lightly played price and the page says why.
SIGN_SALES = 5
SIGN_WINDOW_DAYS = 90
SIGNS = ("+", "-")
SIGN_PAIR = {"+": ("NEAR_MINT", "LIGHTLY_PLAYED"), "-": ("LIGHTLY_PLAYED", "MODERATELY_PLAYED")}
SIGN_NAMES = {"+": "Lightly played plus", "-": "Lightly played minus"}
COND_WORDS = {"NEAR_MINT": "Near mint", "LIGHTLY_PLAYED": "Lightly played", "MODERATELY_PLAYED": "Moderately played"}


def last_sales_average(points, today, need=SIGN_SALES, source=None):
    """(average, sales counted, a day was grouped?) over the newest `need` sales of one condition in the last 90 days.
    points: newest first, as condition_summary()["sales"] holds them (date, sale_count, low, high, source)."""
    cutoff = (today - timedelta(days=SIGN_WINDOW_DAYS)).isoformat()
    total, count, grouped = 0.0, 0, False
    for p in points or []:
        if source and p.get("source") != source:
            continue
        if (p.get("date") or "")[:10] < cutoff:
            continue
        n = p.get("sale_count") or 0
        low, high = p.get("low"), p.get("high")
        if n <= 0 or (low is None and high is None):
            continue
        mid = ((low if low is not None else high) + (high if high is not None else low)) / 2
        take = min(n, need - count)
        total += take * mid
        count += take
        grouped = grouped or n > 1
        if count >= need:
            break
    return (total / count if count else None), count, grouped


def shown_prices(conds, nm_market=None):
    """The Near mint, Lightly played and Moderately played prices a person really sees: for Near mint TCGplayer Market when we have it (nm_market),
    otherwise the honest condition price; for the others the honest condition price. None where there is none."""
    def price(cond):
        v = (conds.get(cond) or {}).get("price")
        return None if v is None else float(v)
    return {"NEAR_MINT": float(nm_market) if nm_market is not None else price("NEAR_MINT"),
            "LIGHTLY_PLAYED": price("LIGHTLY_PLAYED"), "MODERATELY_PLAYED": price("MODERATELY_PLAYED")}


def lp_sign_price(sign, conds, today, nm_market=None):
    """The price of Lightly played plus/minus from a card's condition summary ({condition: entry}, entries carry "sales").
    Returns {sign, price, status ok|low|between|fallback, reason, source, upper, lower, grouped, plain_price}.
    Main rule: the last 5 sales of each side (see above). A plus/minus price must lie BETWEEN the two prices shown next to it (shown_prices), so:
      status ok       both sides have 5 sales and the result lies between the shown prices
      status low      fewer than 5 on a side (what is there is used; the page says "Low data")
      status between  the last sales did not fit between the shown prices (reason not_fit), or were the wrong way round (wrong_order), and both
                      shown prices exist: the price is the middle of those two shown prices (so it always lies between them, even on a day when
                      the two shown prices are themselves in the unusual order)
      status fallback the plain Lightly played price is shown instead; reason says why: not_loaded (a history did not load / was skipped),
                      no_sales (a side has no sale in 90 days), wrong_order (averages the wrong way round and not both neighbours shown),
                      not_fit (only one neighbour has a shown price and the result is on the wrong side of it)"""
    upper_c, lower_c = SIGN_PAIR[sign]
    plain = (conds.get("LIGHTLY_PLAYED") or {})
    shown = shown_prices(conds, nm_market)
    up_p, lo_p = shown[upper_c], shown[lower_c]
    range_ok = up_p is not None and lo_p is not None                       # both neighbours shown: the price must lie between them (whichever is higher today)
    lo_b, hi_b = (min(up_p, lo_p), max(up_p, lo_p)) if range_ok else (None, None)
    out = {"sign": sign, "price": None, "status": "fallback", "reason": None, "source": None, "grouped": False,
           "upper": {"condition": upper_c, "average": None, "sales": 0}, "lower": {"condition": lower_c, "average": None, "sales": 0},
           "plain_price": plain.get("price")}

    def fall(reason):
        out.update(price=plain.get("price"), status="fallback", reason=reason)
        return out

    def middle(reason):
        out.update(price=round((up_p + lo_p) / 2, 2), status="between", reason=reason)
        return out

    sides = [conds.get(upper_c) or {}, conds.get(lower_c) or {}]
    if any(e.get("loaded") is False or e.get("sales_30d") is None for e in sides):
        return fall("not_loaded")
    pts = [e.get("sales") or [] for e in sides]
    # One site for both sides when each has 5 sales there: TCGplayer and eBay prices can differ a lot for the same card
    # (checked on real cards: the halfway price moved up to 57% / 81% when sites were mixed), so mixing is the last resort.
    chosen = None
    for src in SOURCE_ORDER:
        if all(last_sales_average(p, today, source=src)[1] >= SIGN_SALES for p in pts):
            chosen = src
            break
    res = [last_sales_average(p, today, source=chosen) for p in pts]
    out["source"] = SOURCE_LABELS.get(chosen) if chosen else "all sites"
    out["upper"].update(average=res[0][0], sales=res[0][1])
    out["lower"].update(average=res[1][0], sales=res[1][1])
    out["grouped"] = res[0][2] or res[1][2]
    if res[0][1] == 0 or res[1][1] == 0:
        return fall("no_sales")
    if not res[0][0] > res[1][0]:
        return middle("wrong_order") if range_ok else fall("wrong_order")
    price = round((res[0][0] + res[1][0]) / 2, 2)
    if range_ok and not lo_b <= price <= hi_b:
        return middle("not_fit")
    if not range_ok and ((up_p is not None and lo_p is None and price > up_p) or (lo_p is not None and up_p is None and price < lo_p)):
        return fall("not_fit")                                              # only one neighbour is shown and the result is on the wrong side of it
    out["price"] = price
    out["status"] = "ok" if min(res[0][1], res[1][1]) >= SIGN_SALES else "low"
    return out


SHOWING = {"plain": "the plain Lightly played price", "nm": "the Near mint price", "market": "the TCGplayer Market price (Near mint)"}


def showing_words(showing):
    """What is really on the screen when a plus/minus has no price of its own: 'plain', 'nm', 'market' or 'none'."""
    return SHOWING.get(showing)


def sign_note(r, showing=None):
    """One plain-words line saying how a plus/minus price was made (or why something else is shown instead).
    showing: what the page really shows when the price fell back: 'plain' (Lightly played), 'nm' (Near mint), 'market' (TCGplayer Market) or 'none';
    left out, it is 'plain' when plain Lightly played has a price and 'none' when it has not."""
    if not r:
        return ""
    up, lo = COND_WORDS[r["upper"]["condition"]], COND_WORDS[r["lower"]["condition"]]
    if r["status"] == "between":
        return f"Halfway between today's {up.lower()} and {lo.lower()} prices, because the last sales did not fit between them."
    if r["status"] == "fallback":
        why = {"not_loaded": f"the {up.lower()} and {lo.lower()} sales could not be loaded just now",
               "no_sales": f"there is no {up.lower()} or {lo.lower()} sale in the last {SIGN_WINDOW_DAYS} days to compare with",
               "wrong_order": f"the recent {up.lower()} sales did not average higher than the {lo.lower()} ones, so halfway would make no sense",
               "not_fit": f"the last sales gave a price on the wrong side of the {(up if r['sign'] == '+' else lo).lower()} price shown"}.get(r.get("reason"), "there is not enough sale data")
        showing = showing or ("plain" if r.get("plain_price") is not None else "none")
        if showing == "none":
            return f"No price is shown, because {why}, and plain Lightly played has no recent sales either."
        tail = "" if showing == "plain" else ", and plain Lightly played has no recent sales"
        return f"Showing {SHOWING[showing]}, because {why}{tail}."
    n_up, n_lo = r["upper"]["sales"], r["lower"]["sales"]
    start = "About halfway" if r.get("grouped") else "Halfway"       # "about": a day with several sales is valued at the middle of that day's low and high
    if n_up == n_lo == SIGN_SALES:
        body = f"{start} between the last {SIGN_SALES} {up.lower()} and last {SIGN_SALES} {lo.lower()} sales"
    else:
        body = f"{start} between the last {n_up} {up.lower()} and last {n_lo} {lo.lower()} sales we could find"
    return f"{body} ({r['source']}, last {SIGN_WINDOW_DAYS} days)." + (" Low data: fewer than 5 sales on a side." if r["status"] == "low" else "")


def store_sign_rows(cursor, product_id, signs, conds, today, nm_market=None):
    """Compute and save the plus/minus prices a card needs ({"+", "-"} subset). Needs migration 017's table."""
    n = 0
    for sign in signs:
        r = lp_sign_price(sign, conds, today, nm_market)
        cursor.execute(
            "INSERT INTO product_lp_sign_prices (product_id, sign, price, status, reason, source, upper_avg, upper_sales, lower_avg, lower_sales, grouped, checked_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW()) "
            "ON DUPLICATE KEY UPDATE price = VALUES(price), status = VALUES(status), reason = VALUES(reason), source = VALUES(source), "
            "upper_avg = VALUES(upper_avg), upper_sales = VALUES(upper_sales), lower_avg = VALUES(lower_avg), lower_sales = VALUES(lower_sales), "
            "grouped = VALUES(grouped), checked_at = NOW()",
            (product_id, sign, r["price"], r["status"], r["reason"], r["source"],
             None if r["upper"]["average"] is None else round(r["upper"]["average"], 2), r["upper"]["sales"],
             None if r["lower"]["average"] is None else round(r["lower"]["average"], 2), r["lower"]["sales"], int(bool(r["grouped"]))))
        n += 1
    return n


def sign_from_row(row):
    """Rebuild the lp_sign_price() dict from a stored row (the Collection page gets its note this way, with no PokeTrace call)."""
    if not row:
        return None
    sign = row["sign"]
    uc, lc = SIGN_PAIR[sign]
    f = lambda v: None if v is None else float(v)  # noqa: E731
    return {"sign": sign, "price": f(row.get("price")), "status": row.get("status"), "reason": row.get("reason"), "source": row.get("source"),
            "grouped": bool(row.get("grouped")), "plain_price": None,
            "upper": {"condition": uc, "average": f(row.get("upper_avg")), "sales": row.get("upper_sales") or 0},
            "lower": {"condition": lc, "average": f(row.get("lower_avg")), "sales": row.get("lower_sales") or 0}}
