"""One daily budget of cards and products across every page of prices that needs no login, so the whole price list can't be
copied in an afternoon.

  - It counts what is handed out (cards or products), not requests: 10,000 per 24 hours.
  - A logged-out visitor is counted by address (IPv6 per /64), a member by account.
  - One address also has a ceiling of 12,000 for everyone on it together, so that signing up more accounts (3 an hour are
    allowed) does not multiply what one computer can copy.
  - The same page asked for again within the day counts once (reloading the home page, going back, switching a card's
    condition), for everyone behind that address. Only new pages use the budget.
  - This computer, the home network and Tailscale are never counted. The nightly jobs don't use these pages at all.
  - The counts live in the shared limit storage (shared_limits.py, table rate_counters from migration 020), so all web workers
    count together. Without that table each worker counts on its own, in memory.

Every route that answers without login belongs in COUNTED or NOT_COUNTED (tests/test_browse_budget.py checks this).
"""
import ipaddress
import time

from flask import jsonify, request
from flask_login import current_user

from host_addresses import own_lan_networks

DAILY = 10_000           # per visitor address, or per account
NET_DAILY = 12_000       # per address, visitors and every account on it together
WINDOW = 24 * 3600
CODE = "browse_limit"
VISITOR_MESSAGE = ("You've looked at a lot of cards from this connection today, so we've paused new price pages for now. "
                   "Log in to keep browsing, or come back tomorrow.")
MEMBER_MESSAGE = ("You've reached today's browsing limit for your account. New price pages will work again within 24 hours.")
NET_MESSAGE = ("This internet connection has looked at a very large number of cards today, so we've paused new price pages for "
               "now. They will work again within 24 hours.")

_length = lambda key: (lambda body: len(body.get(key) or []))     # noqa: E731
_one = lambda body: 1                                             # noqa: E731


def _edition(body):
    ed = body.get("edition") or {}
    return len(ed.get("gainers") or []) + len(ed.get("drops") or [])


# endpoint -> how many cards or products this answer hands out
COUNTED = {
    "sets.set_cards": _length("cards"),
    "sealed.sealed_search": _length("results"),
    "sealed.sealed_one": _one,
    "poketrace_search": _length("results"),
    "public_card": _one,
    "card_prices": _one,
    "price_history": _one,
    "get_signal": _one,
    "discovery": lambda body: sum(len(body.get(k) or []) for k in ("gainers", "losers", "volume")),
    "new_set": _length("cards"),
    "weekly.weekly_latest": _edition,
    "weekly.weekly_one": _edition,
}
# one card, whatever the query string says (the chosen condition)
BY_PATH = {"public_card", "card_prices", "price_history", "get_signal"}

# Open without login but not part of the price list
NOT_COUNTED = {
    "static": "files",
    "home": "a text line",
    "me": "who is logged in",
    "market_sets": "set names and counts",
    "sets.sets_list": "set names and counts",
    "weekly.weekly_editions": "titles of the weekly articles",
    "shares.view_shared": "one person's own cards, behind a secret link that they hand out; the page refreshes itself",
    "friends.view_invite": "a username",
    "confirm_email_status": "email switch",
    "password_reset_status": "email switch",
    "alert_settings": "login needed once alerts are set up",
    "list_all_alerts": "stand-in while alerts are not set up: empty",
    "list_alerts": "stand-in while alerts are not set up: empty",
    "discord_link": "login",
    "discord_callback": "login",
    "admin_scans": "owner only",
    "admin_scan_photo": "owner only",
}

_HOME_NETS = [ipaddress.ip_network(n) for n in ("127.0.0.0/8", "::1/128", "100.64.0.0/10", "fc00::/7", "fe80::/10")] + list(own_lan_networks())


def at_home(remote, through_tunnel):
    """A request from this computer, the home network or Tailscale. Anything through the public tunnel is a visitor, even
    though the tunnel itself connects from this computer."""
    if through_tunnel:
        return False
    try:
        ip = ipaddress.ip_address(remote or "")
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return any(ip.version == net.version and ip in net for net in _HOME_NETS)


def init_app(app, *, limiter, shared_limiter, visitor_key, client_ip, via_tunnel):
    """Call after every route exists."""
    def applies():
        return (limiter.enabled and request.method == "GET" and request.endpoint in COUNTED
                and not at_home(request.remote_addr, via_tunnel()))

    def keys():
        """(the person's count, the address's count, "this person has had this page")"""
        who = visitor_key()
        page = request.path if request.endpoint in BY_PATH else request.full_path
        return f"browse/{who}", f"browse-net/{client_ip()}", f"browse-seen/{who}/{page}"

    def refusal(key, whole_address):
        wait = max(60, int(shared_limiter.storage.get_expiry(key) - time.time()))
        member = current_user.is_authenticated
        app.logger.warning("browse budget used up on %s (%s)", request.path,
                           "address" if whole_address else "member" if member else "visitor")
        message = NET_MESSAGE if whole_address else MEMBER_MESSAGE if member else VISITOR_MESSAGE
        resp = jsonify(error=message, code=CODE, login=not member and not whole_address)
        resp.status_code = 429
        resp.headers["Retry-After"] = str(wait)
        return resp

    @app.before_request
    def stop_when_used_up():
        # refused before any work (and before any PokeTrace request) once the day's budget is gone
        if not applies():
            return None
        person, net, seen = keys()
        storage = shared_limiter.storage
        for key, most, whole_address in ((net, NET_DAILY, True), (person, DAILY, False)):
            if storage.get(key) >= most and not storage.get(seen):
                return refusal(key, whole_address)
        return None

    @app.after_request
    def count_what_was_handed_out(resp):
        if not applies() or resp.status_code != 200:
            return resp
        body = resp.get_json(silent=True)
        number = COUNTED[request.endpoint](body) if isinstance(body, dict) else 0
        if not number:
            return resp
        storage = shared_limiter.storage
        person, net, seen = keys()
        if storage.incr(seen, WINDOW) > 1:
            return resp                                    # this page was already counted today
        over_net = storage.incr(net, WINDOW, amount=number) > NET_DAILY
        over_person = storage.incr(person, WINDOW, amount=number) > DAILY
        if not (over_net or over_person):
            return resp
        storage.clear(seen)                                # not handed out, so not "seen"
        no = refusal(net if over_net else person, over_net)
        resp.set_data(no.get_data())                       # keep this response's other headers (CORS)
        resp.status_code = 429
        resp.headers["Retry-After"] = no.headers["Retry-After"]
        return resp
