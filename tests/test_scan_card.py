"""/scan-card: reads the name and number with (fake) OCR, then searches our PokeTrace data. No camera, no network."""
import io
import os
import sys
import unittest
from unittest import mock

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from appload import load_app  # noqa: E402


def photo(fmt="PNG"):
    buf = io.BytesIO()
    Image.new("RGB", (300, 420), "white").save(buf, fmt)
    buf.seek(0)
    return buf


class ScanCardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_app()

    def scan(self, ocr_texts, search, data=None):
        client = self.m.app.test_client()
        user = self.m.User(1, "tester", "t@example.com")
        with mock.patch.object(self.m, "load_user", return_value=user), \
             mock.patch.object(self.m.mysql.connector, "connect", return_value=mock.MagicMock()), \
             mock.patch.object(self.m.pytesseract, "image_to_string", side_effect=ocr_texts), \
             mock.patch.object(self.m, "search_cards", side_effect=search) as found:
            with client.session_transaction() as s:
                s["_user_id"], s["_fresh"] = "1", True
            r = client.post("/scan-card", data=data or {"image": (photo(), "scan.png")}, content_type="multipart/form-data")
        return r, found

    def test_name_and_number_search_first(self):
        row = {"poketrace_id": "abc", "name": "Infernape", "set_name": "Twilight Masquerade", "number": "173/167", "image": "x"}
        # 3 reads of the top strip, then the bottom strip
        r, found = self.scan(["Infernape", "Infernape", "Infernape", "173/167"], [{"results": [row]}])
        body = r.get_json()
        self.assertEqual((body["detected_name"], body["detected_number"], body["matches"]), ("Infernape", "173/167", [row]))
        self.assertEqual(found.call_args_list[0].args[0], "Infernape 173/167")

    def test_falls_back_to_name_only(self):
        row = {"poketrace_id": "abc", "name": "Infernape"}
        r, found = self.scan(["Infernape", "", "", "042/167"], [{"results": []}, ({"results": [row]}, 200)])
        self.assertEqual(r.get_json()["matches"], [row])
        self.assertEqual([c.args[0] for c in found.call_args_list], ["Infernape 42/167", "Infernape"])

    def test_unreadable_photo_gives_a_helpful_message(self):
        r, _ = self.scan(["", "", ""], [])
        self.assertIn("search by name", r.get_json()["error"])

    def test_not_an_image_and_missing_file(self):
        r, _ = self.scan([], [], data={"image": (io.BytesIO(b"hello"), "x.png")})
        self.assertEqual(r.status_code, 400)
        r, _ = self.scan([], [], data={"other": "1"})
        self.assertEqual(r.status_code, 400)

    def test_needs_login(self):
        r = self.m.app.test_client().post("/scan-card", data={"image": (photo(), "a.png")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 401)


if __name__ == "__main__":
    unittest.main()
