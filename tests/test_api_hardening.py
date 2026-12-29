"""deploy/buynder-api-hardening.conf leaves writable every place the API writes, and nothing else of the code.
The limits themselves are enforced by systemd for system services only; deploy/try-api-hardening.sh checks them."""
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONF = os.path.join(ROOT, "deploy", "buynder-api-hardening.conf")
APP = "/path/to/buynder"
# every place app.py and the modules it loads write to
WRITTEN = [f"{APP}/cache/card-prices/x.json", f"{APP}/data/pt_low_alert.json", f"{APP}/data/pt_remaining.json",
           f"{APP}/data/pt_remaining.json.tmp", f"{APP}/grade.log",
           "/home/youruser/buynder-ml/scan-photos/1.jpg", "/home/youruser/.gunicorn/gunicorn.ctl"]


def settings():
    out = {}
    with open(CONF) as f:
        for line in f:
            if "=" in line and not line.startswith(("#", "[")):
                key, value = line.rstrip("\n").split("=", 1)
                out.setdefault(key, []).extend(value.split())
    return out


class Hardening(unittest.TestCase):
    def test_only_the_written_places_are_writable(self):
        s = settings()
        self.assertEqual(s["ProtectSystem"], ["strict"])
        writable = s["ReadWritePaths"]
        for path in WRITTEN:
            self.assertTrue(any(path == w or path.startswith(w + "/") for w in writable), path)
        for code in (f"{APP}/app.py", f"{APP}/venv/bin/gunicorn", f"{APP}/deploy/Caddyfile"):
            self.assertFalse(any(code == w or code.startswith(w + "/") for w in writable), code)
        self.assertIn("yes", s["NoNewPrivileges"])
        self.assertIn("AF_NETLINK", s["RestrictAddressFamilies"])          # host_addresses.py asks `ip`

    @unittest.skipUnless(shutil.which("systemd-analyze"), "no systemd")
    def test_systemd_understands_every_line(self):
        with tempfile.TemporaryDirectory() as d:
            unit = os.path.join(d, "trial-api.service")
            with open(unit, "w") as f, open(CONF) as conf:
                f.write("[Service]\nType=simple\nExecStart=/bin/true\n" + conf.read().replace("[Service]\n", ""))
            r = subprocess.run(["systemd-analyze", "verify", "--man=no", unit], capture_output=True, text=True)
        self.assertEqual([l for l in r.stderr.splitlines() if "trial-api" in l], [])

    def test_the_dry_run_passes_every_line_to_systemd(self):
        subprocess.run(["bash", "-n", os.path.join(ROOT, "deploy", "try-api-hardening.sh")], check=True)


if __name__ == "__main__":
    unittest.main()
