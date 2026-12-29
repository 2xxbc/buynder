"""Delete scan history older than 90 days (rows in scan_log and the owner's saved photos). Daily cron line:
  30 4 * * * cd /path/to/buynder && venv/bin/python scripts/scan_cleanup.py >> scan_cleanup.log 2>&1
Reads DB_* from .env itself (never printed)."""
import os
import sys

import mysql.connector
from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
load_dotenv(os.path.join(ROOT, ".env"))
import scan_history  # noqa: E402

conn = mysql.connector.connect(host=os.getenv("DB_HOST", "localhost"), user=os.getenv("DB_USER"),
                               password=os.getenv("DB_PASSWORD"), database=os.getenv("DB_NAME", "pokemarket"))
rows, photos = scan_history.cleanup(conn)
print(f"scan_cleanup: deleted {rows} scan rows and {photos} photos older than {scan_history.KEEP_DAYS} days")
conn.close()
