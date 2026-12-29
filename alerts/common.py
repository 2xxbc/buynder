"""Settings, database and secret-hiding for the alert scripts (engine, Discord bot, email sender).
Secrets come only from ~/pokemarket/.env and are never printed: anything shown goes through redact()."""
import os

SECRET_VARS = ("DB_PASSWORD", "DISCORD_BOT_TOKEN", "DISCORD_CLIENT_SECRET", "RESEND_API_KEY", "POKETRACE_API_KEY")


def load_env():
    from dotenv import load_dotenv
    load_dotenv(os.path.expanduser("~/pokemarket/.env"))


def alerts_enabled():
    """The master switch for price alerts (ALERTS_ENABLED=true in .env). Off by default: no routes, no checks, no DMs."""
    return os.getenv("ALERTS_ENABLED", "false").strip().lower() == "true"


def email_enabled():
    """The email switch. Stays off until Phase 6 (Resend account, DNS records, then EMAIL_ALERTS_ENABLED=true)."""
    return os.getenv("EMAIL_ALERTS_ENABLED", "false").strip().lower() == "true"


def db_connect():
    import mysql.connector
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"), user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"), database=os.getenv("DB_NAME", "pokemarket"))


def table_exists(cur, name):
    cur.execute("SELECT COUNT(*) AS n FROM information_schema.tables WHERE table_schema = DATABASE() AND table_name = %s",
                (name,))
    row = cur.fetchone()
    return bool(row) and (row["n"] if isinstance(row, dict) else row[0]) > 0


def redact(text):
    text = str(text)
    for var in SECRET_VARS:
        value = os.getenv(var)
        if value and len(value) > 6:
            text = text.replace(value, "[hidden]")
    return text


def new_token():
    """43 URL-safe characters (32 random bytes) for an unsubscribe link."""
    import secrets
    return secrets.token_urlsafe(32)
