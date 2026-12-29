"""host_addresses.py parsing and the ops board's "home network only" rule, with a fake `ip` command.
Run:  venv/bin/python -m unittest discover -s tests"""
import importlib
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import host_addresses  # noqa: E402

IP_OUTPUT = """1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever
2: enp3s0    inet 192.168.50.17/24 brd 192.168.50.255 scope global dynamic enp3s0\\       valid_lft 86000sec
3: tailscale0    inet 100.101.102.103/32 scope global tailscale0\\       valid_lft forever
4: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\\       valid_lft forever
"""


def fake_ip(*args, **kwargs):
    return mock.Mock(stdout=IP_OUTPUT)


class HostAddressesTest(unittest.TestCase):
    def test_parse(self):
        with mock.patch("subprocess.run", side_effect=fake_ip), mock.patch("socket.gethostname", return_value="MyBox"):
            self.assertEqual(host_addresses.own_hostnames(), {"192.168.50.17", "100.101.102.103", "mybox.local"})
            self.assertEqual({str(n) for n in host_addresses.own_lan_networks()}, {"192.168.50.0/24"})

    def test_no_ip_command(self):
        with mock.patch("subprocess.run", side_effect=FileNotFoundError), mock.patch("socket.gethostname", return_value="box"):
            self.assertEqual(host_addresses.own_hostnames(), {"box.local"})
            self.assertEqual(host_addresses.own_lan_networks(), set())


class OpsBoardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.join(ROOT, "ops_dashboard"))
        with mock.patch("subprocess.run", side_effect=fake_ip):
            sys.modules.pop("dashboard", None)
            cls.board = importlib.import_module("dashboard")
        cls.client = cls.board.app.test_client()

    def code(self, ip, headers=None):
        return self.client.get("/api/status?sample=1", environ_base={"REMOTE_ADDR": ip}, headers=headers or {}).status_code

    def test_detected_lan_allowed(self):
        self.assertNotEqual(self.code("192.168.50.40"), 403)     # a Pi on the detected LAN
        self.assertNotEqual(self.code("100.70.1.2"), 403)        # Tailscale
        self.assertNotEqual(self.code("127.0.0.1"), 403)

    def test_others_refused(self):
        self.assertEqual(self.code("192.0.2.25"), 403)            # NOT hard-coded any more (192.0.2.x is the reserved documentation range)
        self.assertEqual(self.code("172.17.0.5"), 403)           # docker bridge isn't the LAN
        self.assertEqual(self.code("8.8.8.8"), 403)
        self.assertEqual(self.code("127.0.0.1", {"CF-Connecting-IP": "1.2.3.4"}), 403)   # via Cloudflare


if __name__ == "__main__":
    unittest.main()
