"""Price alert routes (migration 003): rules, delivery settings, Link Discord, unsubscribe. Moved out of app.py into
this module so app.py needs only a few lines. The nightly check is alerts/engine.py; the bot is alerts/discord_bot.py.

THE SWITCH: nothing here does anything until `ALERTS_ENABLED=true` is in .env. While it is off, every alert route
answers "not switched on yet" (503, or an empty list for the read routes), /me reports alerts_enabled=false so the site
hides the Alerts tab and the card page's alert button, and the engine/bot refuse to send. Turn it on only after the
Discord bot steps in docs/REPORT-FINAL.md are done and migrations 001 and 003 have run.
"""
import json
import json_input
import os
import re
import urllib.parse

import mysql.connector
import requests
from flask import redirect, request, session
from flask_login import current_user, login_required

from alerts.rules import MAX_ACTIVE as MAX_ACTIVE_ALERTS, describe as describe_rule, validate_rule  # noqa: F401

ALERT_PATHS = ("/alert-settings", "/alerts", "/create-alert", "/delete-alert", "/discord/")


def alerts_enabled():
    return os.getenv("ALERTS_ENABLED", "false").strip().lower() == "true"


def init_app(app, *, db_config, limiter, server_error, table_exists):
    """Registers the routes and returns alerts_problem(user_id) for /me."""
    @app.before_request
    def alerts_switch():
        if not alerts_enabled() and request.path.startswith(ALERT_PATHS) and request.method != "OPTIONS":
            if request.method == "GET" and request.path.startswith("/alerts"):
                return {"alerts": [], "ready": False, "max": 0}      # the read routes answer an empty, not-ready list
            return {"error": "Price alerts aren't switched on yet."}, 503

    # ============================================================
    # Price alerts (migration 003_price_alerts.sql). Rules live here; alerts/engine.py checks them every night
    # against honest prices and queues ONE digest per user; alerts/discord_bot.py and alerts/email_sender.py send it.
    # ============================================================

    DELIVERY_CHOICES = ("email", "discord", "both", "off")
    EMAIL_KINDS = ("both", "drops", "rises")
    SITE_URL = os.getenv("SITE_URL", "https://buyndermarket.com")
    DISCORD_API = "https://discord.com/api/v10"
    ALERTS_NOT_READY = ({"error": "Price alerts aren't switched on yet."}, 503)


    def discord_configured():
        """True when all four Discord settings are in .env (the Link button is hidden until then)."""
        return all(os.getenv(k) for k in ("DISCORD_CLIENT_ID", "DISCORD_CLIENT_SECRET", "DISCORD_BOT_TOKEN", "DISCORD_GUILD_ID"))


    def discord_redirect_uri():
        return os.getenv("DISCORD_REDIRECT_URI", f"{SITE_URL}/api/discord/callback")


    def email_alerts_on():
        return os.getenv("EMAIL_ALERTS_ENABLED", "false").strip().lower() == "true"


    def honest_nm_price(cursor, product_id):
        """The card's honest Near Mint price (a sale in the last 30 days, checked in the last 30 hours), or None.
        New rules start from it; with None the nightly check starts from its first honest price instead."""
        if not table_exists(cursor, "product_condition_prices"):
            return None
        cursor.execute("SELECT price FROM product_condition_prices WHERE product_id = %s AND card_condition = 'NEAR_MINT' "
                       "AND price IS NOT NULL AND checked_at >= NOW() - INTERVAL 30 HOUR", (product_id,))
        row = cursor.fetchone()
        return float(row["price"]) if row else None


    def alert_json(a):
        out = {k: a.get(k) for k in ("id", "product_id", "rule", "active", "name", "set_name", "image_url", "poketrace_id")}
        for k in ("value", "min_change", "base_price", "last_price", "last_trigger_price"):
            out[k] = float(a[k]) if a.get(k) is not None else None
        for k in ("created_at", "last_checked_at", "last_triggered_at"):
            out[k] = a[k].isoformat() if a.get(k) else None
        out["active"] = bool(a.get("active"))
        out["text"] = describe_rule(a["rule"], a["value"], a.get("min_change"))
        return out


    def get_alert_settings(cursor, user_id):
        """This user's alert settings, with the defaults when they never changed anything."""
        cursor.execute("SELECT delivery, email_kind, email_min_pct, dm_problem FROM alert_settings WHERE user_id = %s", (user_id,))
        s = cursor.fetchone() or {}
        cursor.execute("SELECT discord_username FROM discord_links WHERE user_id = %s", (user_id,))
        d = cursor.fetchone()
        return {
            "delivery": s.get("delivery") or "both",
            "email_kind": s.get("email_kind") or "both",
            "email_min_pct": float(s.get("email_min_pct") or 0),
            "dm_problem": s.get("dm_problem"),
            "discord": {"username": d["discord_username"]} if d else None,
            "discord_available": discord_configured(),
            "email_available": email_alerts_on(),
        }


    @app.route("/alert-settings", methods=["GET", "POST"])
    @login_required
    @limiter.limit("60 per hour", methods=["POST"])
    def alert_settings():
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "alert_settings"):
                return ALERTS_NOT_READY
            if request.method == "POST":
                data = json_input.body()
                delivery = data.get("delivery")
                kind = data.get("email_kind", "both")
                try:
                    min_pct = round(float(data.get("email_min_pct") or 0), 2)
                except (TypeError, ValueError):
                    min_pct = -1
                if delivery not in DELIVERY_CHOICES:
                    return {"error": "Choose email, Discord, both or off."}, 400
                if kind not in EMAIL_KINDS:
                    return {"error": "Choose drops, rises or both."}, 400
                if not 0 <= min_pct <= 100:
                    return {"error": "The minimum change is a % from 0 to 100."}, 400
                import secrets
                cursor.execute(
                    "INSERT INTO alert_settings (user_id, delivery, email_kind, email_min_pct, unsubscribe_token) "
                    "VALUES (%s, %s, %s, %s, %s) ON DUPLICATE KEY UPDATE delivery = VALUES(delivery), "
                    "email_kind = VALUES(email_kind), email_min_pct = VALUES(email_min_pct)",
                    (current_user.id, delivery, kind, min_pct, secrets.token_urlsafe(32)))
                conn.commit()
            return get_alert_settings(cursor, current_user.id)
        except Exception:
            return {"error": server_error("alert_settings")}, 500
        finally:
            cursor.close()
            conn.close()


    ALERT_COLUMNS = """a.id, a.product_id, a.rule, a.value, a.min_change, a.base_price, a.last_price, a.active,
                       a.created_at, a.last_checked_at, a.last_triggered_at, a.last_trigger_price,
                       p.name, p.set_name, p.image_url, p.poketrace_id"""


    @app.route("/alerts")
    @login_required
    def list_all_alerts():
        """All my rules, for the Alerts page."""
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "price_alerts"):
                return {"alerts": [], "ready": False, "max": MAX_ACTIVE_ALERTS}
            cursor.execute(f"SELECT {ALERT_COLUMNS} FROM price_alerts a JOIN products p ON p.id = a.product_id "
                           "WHERE a.user_id = %s ORDER BY p.name, a.id LIMIT 200", (current_user.id,))
            return {"alerts": [alert_json(a) for a in cursor.fetchall()], "ready": True, "max": MAX_ACTIVE_ALERTS}
        except Exception:
            return {"error": server_error("list_all_alerts")}, 500
        finally:
            cursor.close()
            conn.close()


    @app.route("/alerts/<int:product_id>")
    @login_required
    def list_alerts(product_id):
        """My rules for one of my saved cards (the card page)."""
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "price_alerts"):
                return {"alerts": [], "ready": False}
            cursor.execute(f"SELECT {ALERT_COLUMNS} FROM price_alerts a JOIN products p ON p.id = a.product_id "
                           "WHERE a.user_id = %s AND a.product_id = %s ORDER BY a.id LIMIT 50", (current_user.id, product_id))
            return {"alerts": [alert_json(a) for a in cursor.fetchall()], "ready": True}
        except Exception:
            return {"error": server_error("list_alerts")}, 500
        finally:
            cursor.close()
            conn.close()


    @app.route("/create-alert/<int:product_id>", methods=["POST"])
    @login_required
    @limiter.limit("30 per hour")
    def create_alert(product_id):
        data = json_input.body()
        rule, error = validate_rule(data.get("rule"), data.get("value"), data.get("min_change"))
        if error:
            return {"error": error}, 400
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "price_alerts"):
                return ALERTS_NOT_READY
            cursor.execute("SELECT id FROM products WHERE id = %s AND user_id = %s", (product_id, current_user.id))
            if not cursor.fetchone():
                return {"error": "Save this card to your watchlist or collection first."}, 404
            cursor.execute("SELECT COUNT(*) AS n FROM price_alerts WHERE user_id = %s AND active = 1", (current_user.id,))
            if cursor.fetchone()["n"] >= MAX_ACTIVE_ALERTS:
                return {"error": f"You can have up to {MAX_ACTIVE_ALERTS} alerts. Remove one first."}, 400
            # Start from today's honest price: % rules measure from it, below/above need a crossing after it
            start = honest_nm_price(cursor, product_id)
            cursor.execute(
                "INSERT INTO price_alerts (user_id, product_id, rule, value, min_change, base_price, last_price) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (current_user.id, product_id, rule["rule"], rule["value"], rule["min_change"], start, start))
            conn.commit()
            return {"success": True, "id": cursor.lastrowid, "start_price": start,
                    "text": describe_rule(rule["rule"], rule["value"], rule["min_change"])}
        except Exception:
            return {"error": server_error("create_alert")}, 500
        finally:
            cursor.close()
            conn.close()


    @app.route("/delete-alert/<int:alert_id>", methods=["DELETE"])
    @login_required
    def delete_alert(alert_id):
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "price_alerts"):
                return ALERTS_NOT_READY
            cursor.execute("DELETE FROM price_alerts WHERE id = %s AND user_id = %s", (alert_id, current_user.id))
            conn.commit()
            if cursor.rowcount == 0:
                return {"error": "Not found"}, 404
            return {"success": True}
        except Exception:
            return {"error": server_error("delete_alert")}, 500
        finally:
            cursor.close()
            conn.close()


    # ---- "Link Discord account": OAuth2 with scopes identify (who you are) + guilds.join (adds you to the Buynder
    # server, so the bot is allowed to DM you). Only the Discord user ID and username are stored; the access token is
    # used for these two calls, then revoked, and never saved.

    def back_to_alerts(result):
        from flask import redirect
        return redirect(f"{SITE_URL}/alerts?discord={result}", code=302)


    @app.route("/discord/link")
    @login_required
    @limiter.limit("20 per hour")
    def discord_link():
        from flask import redirect
        from urllib.parse import urlencode
        import secrets
        if not discord_configured():
            return back_to_alerts("not_configured")
        state = secrets.token_urlsafe(24)
        session["discord_state"] = state          # checked in the callback: stops someone else's link being attached to you
        query = urlencode({"client_id": os.getenv("DISCORD_CLIENT_ID"), "redirect_uri": discord_redirect_uri(),
                           "response_type": "code", "scope": "identify guilds.join", "state": state, "prompt": "consent"})
        return redirect(f"https://discord.com/oauth2/authorize?{query}", code=302)


    @app.route("/discord/callback")
    @login_required
    @limiter.limit("20 per hour")
    def discord_callback():
        import hmac
        expected = session.pop("discord_state", None)
        if request.args.get("error"):                       # "Cancel" on Discord's page
            return back_to_alerts("cancelled")
        if not expected or not hmac.compare_digest(expected, request.args.get("state", "")):
            return back_to_alerts("expired")
        code = request.args.get("code")
        if not code or not discord_configured():
            return back_to_alerts("error")
        cid, secret = os.getenv("DISCORD_CLIENT_ID"), os.getenv("DISCORD_CLIENT_SECRET")
        try:
            tok = requests.post(f"{DISCORD_API}/oauth2/token", timeout=15, data={
                "grant_type": "authorization_code", "code": code, "redirect_uri": discord_redirect_uri(),
                "client_id": cid, "client_secret": secret})
            if tok.status_code != 200:
                return back_to_alerts("error")
            access = tok.json().get("access_token")
            me = requests.get(f"{DISCORD_API}/users/@me", headers={"Authorization": f"Bearer {access}"}, timeout=15)
            if me.status_code != 200 or not me.json().get("id"):
                return back_to_alerts("error")
            discord_id, username = str(me.json()["id"]), (me.json().get("username") or "")[:40]
            # Join the Buynder server (201 = added, 204 = already there). The bot can only DM people it shares a server with.
            joined = requests.put(f"{DISCORD_API}/guilds/{os.getenv('DISCORD_GUILD_ID')}/members/{discord_id}",
                                  headers={"Authorization": f"Bot {os.getenv('DISCORD_BOT_TOKEN')}"},
                                  json={"access_token": access}, timeout=15).status_code in (201, 204)
            try:                                            # we're done with the token: revoke it (best effort)
                requests.post(f"{DISCORD_API}/oauth2/token/revoke", timeout=10,
                              data={"token": access, "token_type_hint": "access_token", "client_id": cid, "client_secret": secret})
            except requests.RequestException:
                pass
        except requests.RequestException:
            return back_to_alerts("error")

        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "discord_links"):
                return back_to_alerts("not_ready")
            cursor.execute("SELECT user_id FROM discord_links WHERE discord_id = %s", (discord_id,))
            other = cursor.fetchone()
            if other and other["user_id"] != current_user.id:
                return back_to_alerts("taken")
            cursor.execute("INSERT INTO discord_links (user_id, discord_id, discord_username) VALUES (%s, %s, %s) "
                           "ON DUPLICATE KEY UPDATE discord_id = VALUES(discord_id), discord_username = VALUES(discord_username), "
                           "linked_at = NOW()", (current_user.id, discord_id, username))
            cursor.execute("UPDATE alert_settings SET dm_problem = NULL, dm_problem_at = NULL WHERE user_id = %s", (current_user.id,))
            conn.commit()
            return back_to_alerts("linked" if joined else "linked_not_joined")
        except Exception:
            server_error("discord_callback")
            return back_to_alerts("error")
        finally:
            cursor.close()
            conn.close()


    @app.route("/discord/unlink", methods=["POST"])
    @login_required
    def discord_unlink():
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "discord_links"):
                return ALERTS_NOT_READY
            cursor.execute("DELETE FROM discord_links WHERE user_id = %s", (current_user.id,))
            cursor.execute("UPDATE alert_settings SET dm_problem = NULL, dm_problem_at = NULL WHERE user_id = %s", (current_user.id,))
            conn.commit()
            return {"success": True}
        except Exception:
            return {"error": server_error("discord_unlink")}, 500
        finally:
            cursor.close()
            conn.close()


    @app.route("/alerts/retry-discord", methods=["POST"])
    @login_required
    @limiter.limit("10 per hour")
    def retry_discord():
        """'I allowed DMs, try again': clear the banner and queue this user's failed Discord digests once more."""
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "alert_outbox"):
                return ALERTS_NOT_READY
            cursor.execute("UPDATE alert_settings SET dm_problem = NULL, dm_problem_at = NULL WHERE user_id = %s", (current_user.id,))
            cursor.execute("UPDATE alert_outbox SET status = 'queued', attempts = 0, last_error = NULL WHERE user_id = %s "
                           "AND channel = 'discord' AND status = 'failed' AND digest_date >= CURDATE() - INTERVAL 2 DAY",
                           (current_user.id,))
            conn.commit()
            return {"success": True, "requeued": cursor.rowcount}
        except Exception:
            return {"error": server_error("retry_discord")}, 500
        finally:
            cursor.close()
            conn.close()


    @app.route("/alerts/unsubscribe/<token>", methods=["POST"])
    @limiter.limit("20 per hour")
    def unsubscribe_alert_emails(token):
        """One-click unsubscribe from alert emails (the link and the List-Unsubscribe header). No login needed:
        the token is the permission. Email-only becomes off; both becomes Discord only."""
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token or ""):
            return {"error": "This unsubscribe link isn't valid."}, 404
        conn = mysql.connector.connect(**db_config)
        cursor = conn.cursor(dictionary=True)
        try:
            if not table_exists(cursor, "alert_settings"):
                return {"error": "This unsubscribe link isn't valid."}, 404
            cursor.execute("SELECT user_id, delivery FROM alert_settings WHERE unsubscribe_token = %s", (token,))
            row = cursor.fetchone()
            if not row:
                return {"error": "This unsubscribe link isn't valid."}, 404
            new = {"both": "discord", "email": "off"}.get(row["delivery"], row["delivery"])
            cursor.execute("UPDATE alert_settings SET delivery = %s WHERE user_id = %s", (new, row["user_id"]))
            conn.commit()
            return {"success": True, "delivery": new}
        except Exception:
            return {"error": server_error("unsubscribe_alert_emails")}, 500
        finally:
            cursor.close()
            conn.close()


    def alerts_problem(user_id):
        """For /me: 'dms_closed' or 'discord_gone' when the bot couldn't DM this user (the site shows a banner)."""
        try:
            conn = mysql.connector.connect(**db_config)
            cursor = conn.cursor(dictionary=True)
            try:
                if not table_exists(cursor, "alert_settings"):
                    return None
                cursor.execute("SELECT dm_problem FROM alert_settings WHERE user_id = %s", (user_id,))
                row = cursor.fetchone()
                return row["dm_problem"] if row else None
            finally:
                cursor.close()
                conn.close()
        except Exception:
            return None                                    # never let the banner check break logging in

    return alerts_problem
