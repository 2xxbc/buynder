"""The home-screen app files: manifest, icons, page tags, and that the service worker stays minimal and safe."""
import json
import os
import re
import unittest

from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUBLIC = os.path.join(ROOT, "frontend", "public")
STAGE = (0x1B, 0x17, 0x19)


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class ManifestTest(unittest.TestCase):
    def setUp(self):
        self.m = json.loads(read("frontend", "public", "manifest.json"))

    def test_basics(self):
        m = self.m
        self.assertEqual(m["name"], "Buynder")
        self.assertEqual(m["display"], "standalone")
        self.assertEqual(m["start_url"], "/")
        self.assertEqual(m["scope"], "/")
        self.assertEqual(m["theme_color"].lower(), "#1b1719")
        self.assertEqual(m["background_color"].lower(), "#1b1719")

    def test_colours_match_the_site_tokens(self):
        css = read("frontend", "src", "index.css")
        self.assertRegex(css, r"--color-stage:\s*#1B1719", "manifest colours must be the 'stage' token")

    def test_icons_exist_with_the_declared_size(self):
        purposes = set()
        for icon in self.m["icons"]:
            path = os.path.join(PUBLIC, icon["src"].lstrip("/"))
            self.assertTrue(os.path.exists(path), icon["src"])
            w, h = map(int, icon["sizes"].split("x"))
            with Image.open(path) as im:
                self.assertEqual(im.size, (w, h), icon["src"])
                self.assertEqual(im.format, "PNG")
            purposes.add((icon["purpose"], w))
        self.assertIn(("any", 192), purposes)
        self.assertIn(("any", 512), purposes)
        self.assertIn(("maskable", 512), purposes)

    def test_icons_are_solid_squares(self):
        """iOS paints transparent icons black, so every icon must have no transparency."""
        for name in ("apple-touch-icon.png", "icon-192.png", "icon-512.png", "icon-maskable-512.png"):
            with Image.open(os.path.join(PUBLIC, name)) as im:
                self.assertNotIn("A", im.getbands(), name)
                self.assertEqual(im.getpixel((2, 2)), STAGE, name)          # corner = page colour

    def test_apple_touch_icon_is_180(self):
        with Image.open(os.path.join(PUBLIC, "apple-touch-icon.png")) as im:
            self.assertEqual(im.size, (180, 180))

    def test_maskable_icon_keeps_the_logo_inside_the_safe_zone(self):
        """Android may crop to a circle: everything that isn't background must sit in the middle 80%."""
        with Image.open(os.path.join(PUBLIC, "icon-maskable-512.png")) as im:
            bg = Image.new("RGB", im.size, STAGE)
            from PIL import ImageChops
            box = ImageChops.difference(im.convert("RGB"), bg).point(lambda v: 255 if v > 24 else 0).getbbox()
        self.assertIsNotNone(box)
        lo, hi = 512 * 0.1, 512 * 0.9
        self.assertTrue(box[0] >= lo and box[1] >= lo and box[2] <= hi and box[3] <= hi, box)
        # and the circle through the middle 80% contains the corners of that box
        r = 512 * 0.4
        for x, y in ((box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3])):
            self.assertLessEqual(((x - 256) ** 2 + (y - 256) ** 2) ** 0.5, r + 1)


class PageTagsTest(unittest.TestCase):
    def test_index_html_links_the_app(self):
        html = read("frontend", "index.html")
        self.assertIn('rel="manifest" href="/manifest.json"', html)
        self.assertIn("viewport-fit=cover", html)
        self.assertIn('name="apple-mobile-web-app-capable" content="yes"', html)
        self.assertIn('name="apple-mobile-web-app-status-bar-style"', html)
        self.assertIn('rel="apple-touch-icon" href="/apple-touch-icon.png"', html)
        self.assertIn('name="theme-color" content="#1B1719"', html)

    def test_header_clears_the_notch_and_nav_clears_the_home_bar(self):
        app = read("frontend", "src", "App.jsx")
        self.assertIn("pt-[env(safe-area-inset-top)]", app)
        self.assertIn("env(safe-area-inset-bottom)", app)
        auth = read("frontend", "src", "components", "AuthShell.jsx")      # Login and Signup have no header
        self.assertIn("safe-area-inset-top", auth)
        self.assertIn("Back to Buynder", auth)


class ServiceWorkerTest(unittest.TestCase):
    def setUp(self):
        self.sw = read("frontend", "public", "sw.js")
        self.code = "\n".join(l for l in self.sw.splitlines() if not l.strip().startswith("//"))

    def test_stores_only_the_offline_page(self):
        calls = re.findall(r"cache\.(add|addAll|put)\(new Request\('([^']*)'", self.code)
        self.assertEqual(calls, [("add", "/offline.html")])
        self.assertEqual(len(re.findall(r"cache\.(add|addAll|put)\(", self.code)), 1)
        self.assertNotIn("cache.put", self.code)
        self.assertNotIn("addAll", self.code)

    def test_only_page_loads_are_handled(self):
        self.assertIn("req.mode !== 'navigate'", self.code)
        self.assertIn("return", self.code.split("req.mode !== 'navigate'")[1].split("\n")[0])   # anything else: not handled
        self.assertNotIn("/api", self.code)

    def test_network_first_and_old_caches_removed(self):
        self.assertIn("fetch(req).catch", self.code)
        self.assertIn("caches.delete", self.code)

    def test_offline_page_exists_and_is_self_contained(self):
        html = read("frontend", "public", "offline.html")
        self.assertNotRegex(html, r'(src|href)="(https?:)?//')        # no outside files: it must work with no network
        self.assertNotIn("<script src", html)

    def test_registered_in_production_only(self):
        main = read("frontend", "src", "main.jsx")
        self.assertIn("import.meta.env.PROD", main)
        self.assertIn("register('/sw.js')", main)


if __name__ == "__main__":
    unittest.main()
