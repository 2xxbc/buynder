"""The real app on a throwaway database, for friend_requests_flow.py: users ann and bo, password pw-123456.
Run with the app's Python (venv), not the browser one:  venv/bin/python tests/browser/friend_requests_server.py 5203"""
import os
import signal
import sys

TESTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TESTS)
from appload import load_app  # noqa: E402
import bcrypt  # noqa: E402
import mysql.connector  # noqa: E402
import realschema  # noqa: E402
from tempdb import TempDb  # noqa: E402

db = TempDb()
cfg = db.start()
if cfg is None:
    sys.exit("mysqld is not installed")
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
try:
    realschema.load(cfg)
    c = mysql.connector.connect(**cfg)
    cur = c.cursor()
    pw = bcrypt.hashpw(b"pw-123456", bcrypt.gensalt(4)).decode()
    for name in ("ann", "bo"):
        cur.execute("INSERT INTO users (username, email, password_hash) VALUES (%s, %s, %s)", (name, f"{name}@x.com", pw))
    c.commit()
    c.close()
    application = load_app()
    application.app.config["SESSION_COOKIE_SECURE"] = False     # plain http on this computer only; Python would not send a Secure cookie back
    application.db_config.clear()
    application.db_config.update(cfg)          # the same dict every blueprint was handed
    application.app.run(host="127.0.0.1", port=int(sys.argv[1]), threaded=True, use_reloader=False)
finally:
    db.stop()
