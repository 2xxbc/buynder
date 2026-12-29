"""Words for the weekly edition, written from the numbers. No AI service: plain templates with several variants per
sentence, chosen with a random generator seeded by the card and the week (the same input always gives the same text,
two cards in one edition rarely read alike).

Rules for every sentence (the owner's):
  - Say only what our numbers show: price now, price a week ago, the change, sales this week, the 30-day average.
  - Never give a reason for a move (no news, tournaments, hype). We don't see why prices move, and the text says so.
  - General information, not advice: no "buy", "invest", "sell now", no promises.
"""
import random

DISCLAIMER = ("Prices can go up or down, and a move this week says nothing certain about next week. "
              "This is general information drawn from recent sales, not financial advice.")


def money(x):
    return f"${x:,.2f}"


def pct(x):
    return f"{abs(x):.1f}%"


def _pick(rng, options):
    return options[rng.randrange(len(options))]


def vs_average(price, avg30):
    """A fact about the 30-day average, or None when it adds nothing (within 3%)."""
    if not avg30 or avg30 <= 0:
        return None
    gap = (price - avg30) / avg30 * 100
    if abs(gap) < 3:
        return "Today's price is close to its 30-day average of " + money(avg30) + "."
    if gap > 0:
        return f"Today's price is {pct(gap)} above its 30-day average of {money(avg30)}."
    return f"Today's price is {pct(gap)} below its 30-day average of {money(avg30)}."


def sales_phrase(n):
    if n == 1:
        return "1 sale"
    return f"{n} sales"


def thin_note(rng, sales):
    """Said when the number of sales behind the move is small (10 or fewer)."""
    if sales > 10:
        return None
    return _pick(rng, [
        "That is not many sales, so one or two sales can move the price a lot.",
        "With so few sales behind it, treat the move as a hint rather than a trend.",
        "It is a thin market: a handful of sales is all this rests on.",
    ])


def card_text(card, kind, week):
    """card: dict with name, price_now, price_before, change_pct, sales_week, avg30d. kind: 'gain' or 'drop'."""
    rng = random.Random(f"{week}:{card['id']}")
    name, now, before = card["name"], card["price_now"], card["price_before"]
    change, sales = abs(card["change_pct"]), card["sales_week"]
    diff = abs(now - before)
    up = kind == "gain"

    if up:
        opener = _pick(rng, [
            f"{name} rose from {money(before)} to {money(now)} this week, up {pct(change)}.",
            f"A week ago {name} was {money(before)}. It is now {money(now)}, a rise of {pct(change)} ({money(diff)}).",
            f"{name} is up {pct(change)} on the week: {money(before)} then, {money(now)} now.",
            f"The price of {name} climbed {money(diff)}, from {money(before)} to {money(now)} (up {pct(change)}).",
        ])
    else:
        opener = _pick(rng, [
            f"{name} slipped from {money(before)} to {money(now)} this week, down {pct(change)}.",
            f"A week ago {name} was {money(before)}. It is now {money(now)}, a fall of {pct(change)} ({money(diff)}).",
            f"{name} is down {pct(change)} on the week: {money(before)} then, {money(now)} now.",
            f"The price of {name} dropped {money(diff)}, from {money(before)} to {money(now)} (down {pct(change)}).",
        ])
    evidence = _pick(rng, [
        f"We counted {sales_phrase(sales)} of it over the week.",
        f"There were {sales_phrase(sales)} behind the move.",
        f"The week's price rests on {sales_phrase(sales)}.",
    ])
    parts = [opener, evidence, vs_average(now, card.get("avg30d")), thin_note(rng, sales)]
    why = _pick(rng, [
        "Our numbers show what moved and by how much, not why.",
        "We can't tell from the sales data what caused it.",
        "The reason isn't something our data can show.",
    ])
    if up:
        close = _pick(rng, [
            "Worth checking if you own this one.",
            "If this card is in your collection, it is worth a look at its current price.",
            "Owners may want to check where it sits now.",
        ])
    else:
        close = _pick(rng, [
            "Could be a good time to look if you wanted it.",
            "If this one is on your wish list, the lower price is worth a look.",
            "If you have been waiting on this card, it is worth checking where it sits now.",
        ])
    parts += [why, close]
    return " ".join(p for p in parts if p)


def intro(edition):
    """The few lines under the title, only facts about how the list was made."""
    s = edition["stats"]
    lines = [f"Every Saturday we compare card prices with a week earlier and list the biggest gainers and the biggest drops. "
             f"This edition compares {s['window_from']} with {s['window_to']}."]
    lines.append(f"{s['considered']:,} cards were checked. {s['qualified']:,} had enough recent sales and a high enough price "
                 "to count; the rest are left out, because a few sales can fake a big move in a thin market.")
    n_g, n_d = len(edition["gainers"]), len(edition["drops"])
    if n_g < 5 or n_d < 5:
        lines.append(f"Fewer than the usual five in a list this week: {n_g} gainer{'s' if n_g != 1 else ''} and {n_d} "
                     f"drop{'s' if n_d != 1 else ''} passed our checks. We publish fewer cards rather than weaker ones.")
    lines.append("We show what the prices did, not why. Our numbers don't tell us the reason.")
    return lines


def title(window_from, window_to):
    return f"Weekly price movers: {window_from} to {window_to}"


def description(n_gain, n_drop):
    return (f"{n_gain} Pokémon cards that gained and {n_drop} that dropped in price this week, with price now, price a week "
            "ago, sales and what it may mean for collectors. General information, not financial advice.")
