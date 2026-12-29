"""The development server answers this computer only, unless it is started with `npm run dev:lan` (phone testing).
Starts a real Vite on a free port. Skips without node or frontend/node_modules."""
import json
import os
import shutil
import socket
import subprocess
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRONT = os.path.join(ROOT, "frontend")
VITE = os.path.join(FRONT, "node_modules", "vite", "bin", "vite.js")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def listening_on(port):
    """The local addresses something listens on for this port, from the kernel's own tables."""
    found = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        with open(table) as f:
            for line in f.readlines()[1:]:
                local, state = line.split()[1], line.split()[3]
                address, p = local.split(":")
                if state == "0A" and int(p, 16) == port:
                    found.add(address)
    return found


LOOPBACK = {"0100007F", "00000000000000000000000001000000"}


class DevServer(unittest.TestCase):
    def addresses(self, *extra):
        if not (shutil.which("node") and os.path.exists(VITE)):
            self.skipTest("node or frontend/node_modules missing")
        port = free_port()
        proc = subprocess.Popen(["node", VITE, "--port", str(port), *extra], cwd=FRONT,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(200):
                if listening_on(port):
                    return listening_on(port)
                time.sleep(0.1)
            self.fail("the dev server did not start")
        finally:
            proc.terminate()
            proc.wait(timeout=20)

    def test_this_computer_only_by_default(self):
        found = self.addresses()
        self.assertTrue(found <= LOOPBACK, found)

    def test_the_lan_has_to_be_asked_for(self):
        with open(os.path.join(FRONT, "package.json")) as f:
            self.assertEqual(json.load(f)["scripts"]["dev:lan"], "vite --host 0.0.0.0")
        self.assertIn("00000000", self.addresses("--host", "0.0.0.0"))


if __name__ == "__main__":
    unittest.main()
