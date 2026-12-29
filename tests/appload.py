"""Import app.py for tests without .env, MySQL or the network.
dotenv.load_dotenv is replaced before the import, so the real .env is never read; every
mysql.connector.connect call gets a MagicMock unless a test patches it."""
import os
os.environ.setdefault("BUYNDER_ML_URL", "off")   # tests never call the local image service
import tempfile
os.environ.setdefault("SCAN_PHOTO_DIR", tempfile.mkdtemp(prefix="buynder-test-photos-"))   # tests never write into the real ~/buynder-ml/scan-photos
import sys
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def load_app(own_hosts=frozenset({"10.9.8.7", "testbox.local"}), dev_hosts=""):
    for name in [m for m in sys.modules if m in ("app", "host_addresses")]:
        del sys.modules[name]
    os.environ.update({"SECRET_KEY": "test-secret", "DEV_HOSTS": dev_hosts, "COOKIE_SECURE": "true"})
    import host_addresses
    with mock.patch("dotenv.load_dotenv"), \
         mock.patch.object(host_addresses, "own_hostnames", return_value=set(own_hosts)), \
         mock.patch("mysql.connector.connect"):
        import app
    app.app.config["TESTING"] = True
    app.limiter.enabled = False if hasattr(app, "limiter") else None
    return app
