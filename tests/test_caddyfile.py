"""deploy/Caddyfile on a throwaway Caddy (a free port, a stand-in API): http -> https for public visitors only, HSTS,
the enforced content policy, and hidden files answering 404. The live Caddy is never touched. Skips without caddy."""
import http.client
import os
import re
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CADDY = shutil.which("caddy")
PUBLIC = "buyndermarket.com"


class Api(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"api:" + self.path.encode())

    def log_message(self, *args):
        pass


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class PagesFitThePolicy(unittest.TestCase):
    def test_no_inline_scripts_or_click_handlers(self):
        """The enforced policy would silently switch these off."""
        for parts in (("frontend", "index.html"), ("frontend", "public", "offline.html")):
            with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
                html = f.read()
            self.assertIsNone(re.search(r"<[^>]+\son[a-z]+\s*=", html), parts)
            self.assertIsNone(re.search(r"<script(?![^>]*\ssrc=)", html), parts)


class CaddyfileTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CADDY:
            raise unittest.SkipTest("caddy is not installed")
        cls.tmp = tempfile.TemporaryDirectory()
        site = os.path.join(cls.tmp.name, "site")
        for name in ("index.html", "assets/app.js", "sw.js", "manifest.json", ".well-known/check.txt",
                     ".env", ".git/config", "assets/app.js.map", "app.py", "dump.sql", "robots.txt"):
            path = os.path.join(site, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write("file:" + name)
        cls.api = ThreadingHTTPServer(("127.0.0.1", 0), Api)
        threading.Thread(target=cls.api.serve_forever, daemon=True).start()
        cls.port = free_port()
        with open(os.path.join(ROOT, "deploy", "Caddyfile")) as f:
            config = f.read()
        config = config.replace(":5180 {", f":{cls.port} {{").replace("/path/to/buynder/frontend/dist", site)
        config = config.replace("127.0.0.1:5050", f"127.0.0.1:{cls.api.server_port}")
        conf = os.path.join(cls.tmp.name, "Caddyfile")
        with open(conf, "w") as f:
            f.write(config)
        env = dict(os.environ, DEV_CONNECT_SRC="http://dev.example:5050", XDG_CONFIG_HOME=cls.tmp.name, XDG_DATA_HOME=cls.tmp.name)
        cls.proc = subprocess.Popen([CADDY, "run", "--config", conf, "--adapter", "caddyfile"], env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=1).close()
                return
            except OSError:
                time.sleep(0.1)
        cls.tearDownClass()
        raise RuntimeError("caddy did not start (check the Caddyfile)")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)
        cls.api.shutdown()
        cls.api.server_close()
        cls.tmp.cleanup()

    def get(self, path, host=PUBLIC, scheme=None, **headers):
        headers = {"Host": host, **{k.replace("_", "-"): v for k, v in headers.items()}}
        if scheme:
            headers.update({"Cf-Visitor": f'{{"scheme":"{scheme}"}}', "X-Forwarded-Proto": scheme})
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", path, headers=headers)
        r = c.getresponse()
        body = r.read().decode("latin-1")
        c.close()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, body

    def test_robots_txt_is_served_as_text_not_the_home_page_or_a_404(self):
        status, headers, body = self.get("/robots.txt", scheme="https")
        self.assertEqual((status, body), (200, "file:robots.txt"))
        self.assertTrue(headers["content-type"].startswith("text/plain"), headers["content-type"])

    def test_public_http_visitors_are_sent_to_https(self):
        for host in (PUBLIC, "www." + PUBLIC):
            status, headers, _ = self.get("/card/abc?x=1", host=host, scheme="http")
            self.assertEqual((status, headers["location"]), (308, f"https://{host}/card/abc?x=1"))
        self.assertEqual(self.get("/api/me", scheme="http")[0], 308)
        status, headers, _ = self.get("/", X_Forwarded_Proto="http")
        self.assertEqual(status, 308)

    def test_no_loop_and_the_home_network_stays_on_http(self):
        self.assertEqual(self.get("/", scheme="https")[0], 200)
        # Cloudflare's own word wins, so a proxy in between saying "http" can't cause a loop
        self.assertEqual(self.get("/", Cf_Visitor='{"scheme":"https"}', X_Forwarded_Proto="http")[0], 200)
        self.assertEqual(self.get("/")[0], 200)
        for host in ("localhost", "10.1.2.3:5180", "100.64.0.1", "server.local"):
            self.assertEqual(self.get("/", host=host)[0], 200, host)
            self.assertEqual(self.get("/", host=host, scheme="http")[0], 200, host)

    def test_hsts_on_public_https_only(self):
        for path in ("/", "/api/me", "/assets/app.js"):
            self.assertEqual(self.get(path, scheme="https")[1].get("strict-transport-security"), "max-age=15552000", path)
        self.assertNotIn("strict-transport-security", self.get("/", scheme="http")[1])
        self.assertNotIn("strict-transport-security", self.get("/", host="localhost", scheme="https")[1])

    def test_content_policy_is_enforced(self):
        public = self.get("/", scheme="https")[1]
        self.assertNotIn("content-security-policy-report-only", public)
        csp = public["content-security-policy"]
        for part in ("default-src 'self'", "script-src 'self';", "frame-ancestors 'none'", "object-src 'none'"):
            self.assertIn(part, csp)
        for private in ("localhost", "dev.example", "http://"):
            self.assertNotIn(private, csp)
        # offline mode's service worker fetches the fonts itself, which counts as connect-src
        connect = csp.split("connect-src ")[1].split(";")[0]
        for host in ("https://fonts.googleapis.com", "https://fonts.gstatic.com"):
            self.assertIn(host, connect)
        home = self.get("/", host="10.1.2.3:5180")[1]["content-security-policy"]
        for part in ("http://10.1.2.3:5050", "http://localhost:5050", "http://dev.example:5050"):
            self.assertIn(part, home.split("connect-src ")[1].split(";")[0])
        self.assertIn("http://10.1.2.3:5050", home.split("img-src ")[1].split(";")[0])

    def test_hidden_and_source_files_are_not_found(self):
        for path in ("/.env", "/.git/config", "/.ENV", "/%2eenv", "/assets/app.js.map", "/app.py", "/dump.sql", "/x/.htpasswd",
                     "/backup.sql.gz", "/nothing.php.bak"):
            status, _, body = self.get(path, scheme="https")
            self.assertEqual(status, 404, path)
            self.assertNotIn("file:", body)

    def test_the_site_still_works(self):
        for path, want in (("/.well-known/check.txt", "file:.well-known/check.txt"), ("/sw.js", "file:sw.js"),
                           ("/manifest.json", "file:manifest.json"), ("/portfolio", "file:index.html"),
                           ("/card/saved/5", "file:index.html"), ("/api/me", "api:/me")):
            self.assertEqual(self.get(path, scheme="https")[2], want, path)
        self.assertIn("immutable", self.get("/assets/app.js", scheme="https")[1]["cache-control"])
        self.assertEqual(self.get("/", scheme="https")[1]["x-frame-options"], "DENY")


if __name__ == "__main__":
    unittest.main()
