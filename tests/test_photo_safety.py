"""Photos a visitor sends: only accepted formats are ever parsed, the size is checked before decoding, iPhone (MPO) photos still work.
Before the fix, Pillow was allowed to try every format it knows (EPS, TIFF, GIF, BMP...) on an upload, and only AFTER parsing did we look at the name of
the format. The checks below fail on that old behaviour: the other formats' readers must never run.
Run:  python -m unittest tests.test_photo_safety"""
import io
import os
import re
import sys
import unittest
from unittest import mock

from PIL import BmpImagePlugin, EpsImagePlugin, GifImagePlugin, IcoImagePlugin, Image, PsdImagePlugin, TiffImagePlugin, ImageFile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
READERS = {"EPS": EpsImagePlugin.EpsImageFile, "TIFF": TiffImagePlugin.TiffImageFile, "GIF": GifImagePlugin.GifImageFile,
           "BMP": BmpImagePlugin.BmpImageFile, "ICO": IcoImagePlugin.IcoImageFile, "PSD": PsdImagePlugin.PsdImageFile}


def raw(fmt, size=(40, 56), **save):
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, fmt, **save)
    return buf.getvalue()


def mpo():
    buf = io.BytesIO()
    Image.new("RGB", (40, 56), "red").save(buf, "MPO", save_all=True, append_images=[Image.new("RGB", (40, 56), "blue")])
    return buf.getvalue()


def other_format_files():
    files = {name: raw(name) for name in ("TIFF", "GIF", "BMP", "ICO", "PSD" if False else "BMP")}
    files["EPS"] = b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n%%EndComments\nshowpage\n"
    return files


class Readers:
    """Makes every other format's reader raise if Pillow ever starts parsing with it."""
    def __enter__(self):
        self.called = []
        self.patches = []
        for name, cls in READERS.items():
            def boom(this, _name=name):
                self.called.append(_name)
                raise SyntaxError("reader ran")
            p = mock.patch.object(cls, "_open", boom)
            p.start()
            self.patches.append(p)
        return self

    def __exit__(self, *exc):
        for p in self.patches:
            p.stop()


class SafeImage(unittest.TestCase):
    def test_other_formats_are_never_parsed(self):
        import safe_image
        for name, data in other_format_files().items():
            with Readers() as r:
                with self.assertRaises(safe_image.BadPhoto) as cm:
                    safe_image.open_photo(data)
            self.assertEqual(cm.exception.kind, "type", name)
            self.assertEqual(r.called, [], f"{name}: its reader must not run")

    def test_photos_we_accept_open(self):
        import safe_image
        for fmt in ("JPEG", "PNG", "WEBP"):
            self.assertEqual(safe_image.open_photo(raw(fmt)).format, fmt)

    def test_an_iphone_photo_with_extra_pictures_still_opens(self):
        import safe_image
        img = safe_image.open_photo(mpo())
        self.assertEqual(img.format, "MPO")
        img.load()
        self.assertEqual(img.size, (40, 56))

    def test_too_many_pixels_is_refused_before_any_pixel_is_decoded(self):
        import safe_image
        big = io.BytesIO()
        Image.new("1", (9000, 9000)).save(big, "PNG")           # tiny file, 81 megapixels
        with mock.patch.object(ImageFile.ImageFile, "load", side_effect=AssertionError("decoded")):
            with self.assertRaises(safe_image.BadPhoto) as cm:
                safe_image.open_photo(big.getvalue())
        self.assertEqual(cm.exception.kind, "size")

    def test_garbage_is_not_a_photo(self):
        import safe_image
        for data in (b"", b"hello", os.urandom(300)):
            with self.assertRaises(safe_image.BadPhoto):
                safe_image.open_photo(data)

    def test_the_photo_format_note_for_scan_history_ignores_other_formats(self):
        import safe_image
        with Readers() as r:
            self.assertIsNone(safe_image.photo_format(other_format_files()["EPS"]))
        self.assertEqual(r.called, [])
        self.assertEqual(safe_image.photo_format(raw("PNG")), "PNG")


class Routes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()

    def scan(self, data, name="x.png"):
        client = self.m.app.test_client()
        user = self.m.User(1, "tester", "t@example.com")
        self.m.limiter.enabled = False
        with mock.patch.object(self.m, "load_user", return_value=user), \
             mock.patch.object(self.m.mysql.connector, "connect", return_value=mock.MagicMock()), \
             mock.patch.object(self.m.pytesseract, "image_to_string", return_value=""), \
             mock.patch.object(self.m, "search_cards", return_value=[]):
            with client.session_transaction() as s:
                s["_user_id"], s["_fresh"] = "1", True
            return client.post("/scan-card", data={"image": (io.BytesIO(data), name)}, content_type="multipart/form-data")

    def test_scan_card_never_parses_other_formats(self):
        for name, data in other_format_files().items():
            with Readers() as r:
                resp = self.scan(data)
            self.assertEqual(resp.status_code, 400, name)
            self.assertIn("JPG, PNG or WebP", resp.get_json()["error"])
            self.assertEqual(r.called, [], f"/scan-card: {name} reader ran")

    def test_scan_card_still_takes_iphone_and_normal_photos(self):
        for data in (mpo(), raw("JPEG"), raw("PNG"), raw("WEBP")):
            self.assertEqual(self.scan(data).status_code, 200)

    def test_scan_card_refuses_a_huge_photo_with_the_size_message(self):
        big = io.BytesIO()
        Image.new("1", (9000, 9000)).save(big, "PNG")
        resp = self.scan(big.getvalue())
        self.assertEqual(resp.status_code, 400)
        self.assertIn("too large", resp.get_json()["error"])

    def test_grade_photo_reader_never_parses_other_formats(self):
        import grade_routes
        for name, data in other_format_files().items():
            with self.m.app.test_request_context("/grade-photo", method="POST", data={"front": (io.BytesIO(data), "f.jpg")},
                                                 content_type="multipart/form-data"):
                with Readers() as r:
                    jpeg, err = grade_routes.read_photo("front")
            self.assertIsNone(jpeg, name)
            self.assertIn("JPG, PNG or WebP", err)
            self.assertEqual(r.called, [], f"grade: {name} reader ran")

    def test_grade_photo_reader_takes_iphone_photos(self):
        import grade_routes
        with self.m.app.test_request_context("/grade-photo", method="POST", data={"front": (io.BytesIO(mpo()), "f.jpg")},
                                             content_type="multipart/form-data"):
            jpeg, err = grade_routes.read_photo("front")
        self.assertIsNone(err)
        self.assertTrue(jpeg.startswith(b"\xff\xd8"))


class Source(unittest.TestCase):
    def test_every_upload_reader_names_its_formats(self):
        """No Image.open on a visitor's bytes without a formats list (app.py scan, grade_routes, scan_history, ml/service)."""
        for name in ("app.py", "grade_routes.py", "scan_history.py", "ml/service.py"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as f:
                src = f.read()
            for m in re.finditer(r"Image\.open\(([^\n]*)\)", src):
                self.assertIn("formats", m.group(1), f"{name}: {m.group(0)}")

    def test_pillow_is_pinned_to_13(self):
        with open(os.path.join(ROOT, "requirements.txt")) as f:
            self.assertRegex(f.read(), r"(?m)^pillow==13\.0\.0$")
        self.assertGreaterEqual(int(Image.__version__.split(".")[0]), 13) if os.environ.get("BUYNDER_CHECK_PILLOW_RUNTIME") else None


if __name__ == "__main__":
    unittest.main()
