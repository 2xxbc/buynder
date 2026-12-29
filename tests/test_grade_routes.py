"""grade_routes.py: login, photo checks, ML service down, the gate stops bad photos, a good pair returns an estimate."""
import io
import os
import sys
import unittest
from unittest import mock

from flask import Flask
from flask_login import LoginManager, UserMixin
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import grade_routes as gr  # noqa: E402


class U(UserMixin):
    id = "1"


class Limiter:
    def limit(self, rule):
        return lambda fn: fn


def jpeg(size=(40, 60)):
    b = io.BytesIO()
    Image.new("RGB", size, (90, 90, 90)).save(b, "JPEG")
    return b.getvalue()


def measures(edge=0.005):
    return {"ok": True, "problems": [], "annotated": "data:image/jpeg;base64,AA==",
            "centering": {"lr": [50, 50], "tb": [50, 50], "widths": {}},
            "edges": {k: {"share": edge, "spots": []} for k in ("top", "bottom", "left", "right")},
            "corners": {k: {"share": 0.02} for k in ("top left", "top right", "bottom left", "bottom right")},
            "surface": {"share": 0.0, "area": 99999, "spots": []}}


class RoutesTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.secret_key = "x"
        lm = LoginManager(app)
        lm.user_loader(lambda uid: U())
        gr.init_app(app, limiter=Limiter())
        self.app = app
        self.c = app.test_client()

    def login(self):
        with self.c.session_transaction() as s:
            s["_user_id"] = "1"

    def post(self, url, **files):
        return self.c.post(url, data={k: (io.BytesIO(v), "p.jpg") if isinstance(v, bytes) else v for k, v in files.items()}, content_type="multipart/form-data")

    def test_each_request_leaves_one_log_line_without_the_photo(self):
        import tempfile
        self.login()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(gr, "LOG_FILE", os.path.join(d, "grade.log")):
            with mock.patch.object(gr, "ml_grade_photo", return_value=measures()):
                self.post("/grade-photo", image=jpeg(), side="front")
            self.post("/grade-photo", image=jpeg(), side="sideways")
            self.post("/grade-check", front=b"not a picture")
            lines = open(os.path.join(d, "grade.log"), encoding="utf-8").read().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn("/grade-photo user=1", lines[0])
        self.assertIn("status=200", lines[0])
        self.assertIn("status=400", lines[1])
        self.assertIn("status=400", lines[2])
        self.assertRegex(lines[0], r"in=\d+B .* total=\d+ms ml=\d+ms")
        self.assertNotIn("base64", "".join(lines))

    def test_a_log_file_that_cannot_be_written_does_not_break_the_check(self):
        self.login()
        with mock.patch.object(gr, "LOG_FILE", "/nonexistent-folder/grade.log"), mock.patch.object(gr, "ml_grade_photo", return_value=measures()):
            self.assertEqual(self.post("/grade-photo", image=jpeg(), side="front").status_code, 200)

    def test_login_needed(self):
        self.assertEqual(self.post("/grade-photo", image=jpeg(), side="front").status_code, 401)
        self.assertEqual(self.post("/grade-check", front=jpeg()).status_code, 401)

    def test_one_photo_gate_passes_the_problems_to_the_browser(self):
        self.login()
        bad = {"ok": False, "problems": [{"code": "blurry", "text": "This photo is blurry."}], "preview": "data:x", "outline": [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]], "centering": {"secret": 1}}
        with mock.patch.object(gr, "ml_grade_photo", return_value=bad):
            r = self.post("/grade-photo", image=jpeg(), side="front")
        j = r.get_json()
        self.assertEqual(r.status_code, 200)
        self.assertFalse(j["ok"])
        self.assertEqual(j["problems"][0]["code"], "blurry")
        self.assertNotIn("centering", j)
        self.assertEqual(len(j["outline"]), 4)           # the outline goes to the browser, to draw on the owner's own photo
        self.assertNotIn("preview", j)                   # a stretched crop of the found shape never does

    def test_a_sideways_phone_photo_is_turned_upright_before_it_is_measured(self):
        self.login()
        im = Image.new("RGB", (300, 200), (40, 40, 40))                    # stored 300 wide x 200 tall ...
        exif = Image.Exif()
        exif[0x0112] = 6                                                  # ... with "rotate 90 degrees" = shown 200 wide x 300 tall
        buf = io.BytesIO()
        im.save(buf, "JPEG", exif=exif)
        seen = {}
        def fake(data, side, level=False, hint=None):
            seen["size"] = Image.open(io.BytesIO(data)).size
            return {"ok": True, "problems": []}
        with mock.patch.object(gr, "ml_grade_photo", side_effect=fake):
            r = self.c.post("/grade-photo", data={"side": "front", "image": (io.BytesIO(buf.getvalue()), "p.jpg")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(seen["size"], (200, 300))

    def test_bad_side_and_bad_files(self):
        self.login()
        self.assertEqual(self.post("/grade-photo", image=jpeg(), side="left").status_code, 400)
        r = self.c.post("/grade-photo", data={"side": "front", "image": (io.BytesIO(b"not an image"), "p.jpg")}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.post("/grade-photo", side="front").status_code, 400)

    def test_ml_down_is_503_not_a_crash(self):
        self.login()
        with mock.patch.object(gr, "ml_grade_photo", return_value=None):
            self.assertEqual(self.post("/grade-photo", image=jpeg(), side="front").status_code, 503)
            self.assertEqual(self.post("/grade-check", front=jpeg(), back=jpeg()).status_code, 503)

    def test_check_refuses_when_a_photo_fails_the_gate(self):
        self.login()
        bad = {"ok": False, "problems": [{"code": "glare", "text": "Glare on the lower left."}]}
        with mock.patch.object(gr, "ml_grade_photo", side_effect=lambda data, side, level=False, hint=None: measures() if side == "front" else bad):
            j = self.post("/grade-check", front=jpeg(), back=jpeg()).get_json()
        self.assertFalse(j["ok"])
        self.assertNotIn("result", j)
        self.assertTrue(j["front"]["ok"])
        self.assertEqual(j["back"]["problems"][0]["code"], "glare")

    def test_check_returns_an_estimate_with_the_disclaimer(self):
        self.login()
        with mock.patch.object(gr, "ml_grade_photo", side_effect=lambda data, side, level=False, hint=None: measures()):
            j = self.post("/grade-check", front=jpeg(), back=jpeg()).get_json()
        self.assertTrue(j["ok"])
        self.assertEqual(j["result"]["grade"], 10)
        self.assertIn("not an official grade", j["result"]["disclaimer"])
        self.assertIn("annotated", j["front"])

    def test_front_only_is_allowed_but_low_confidence(self):
        self.login()
        with mock.patch.object(gr, "ml_grade_photo", side_effect=lambda data, side, level=False, hint=None: measures()):
            j = self.post("/grade-check", front=jpeg()).get_json()
        self.assertEqual(j["result"]["confidence"], "low")

    def test_ml_off(self):
        self.login()
        with mock.patch.object(gr, "ML_URL", "off"):
            self.assertEqual(self.post("/grade-photo", image=jpeg(), side="front").status_code, 503)


class HintAndLevelTest(unittest.TestCase):
    setUp = RoutesTest.setUp
    login = RoutesTest.login
    def sent(self, **form):
        """Post a photo with extra form fields; return the (level, hint) the ML call got."""
        self.login()
        seen = {}

        def fake(data, side, level=False, hint=None):
            seen["level"], seen["hint"] = level, hint
            return measures()
        with mock.patch.object(gr, "ml_grade_photo", side_effect=fake):
            r = self.c.post("/grade-photo", data={"image": (io.BytesIO(jpeg()), "p.jpg"), "side": "front", **form}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        return seen["level"], seen["hint"]

    def test_no_hint_and_no_level_by_default(self):
        self.assertEqual(self.sent(), (False, None))

    def test_a_good_hint_and_level_are_passed_on(self):
        level, hint = self.sent(level="1", hint="[[0.1,0.1],[0.9,0.1],[0.9,0.9],[0.1,0.9]]")
        self.assertTrue(level)
        self.assertEqual(hint, [[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])

    def test_carrying_on_is_passed_on_only_when_asked_for(self):
        self.login()
        seen = []

        def fake(data, side, level=False, hint=None, lenient=False):
            seen.append(lenient)
            return dict(measures(), soft=[{"code": "blurry", "text": "x"}]) if lenient else measures()
        with mock.patch.object(gr, "ml_grade_photo", side_effect=fake):
            for form in ({}, {"lenient": "1"}, {"lenient": "yes"}):
                r = self.c.post("/grade-photo", data={"image": (io.BytesIO(jpeg()), "p.jpg"), "side": "front", **form}, content_type="multipart/form-data")
                self.assertEqual(r.status_code, 200)
            self.assertEqual(seen, [False, True, False])
            self.assertEqual(r.get_json().get("soft"), None)
            r = self.c.post("/grade-photo", data={"image": (io.BytesIO(jpeg()), "p.jpg"), "side": "front", "lenient": "1"}, content_type="multipart/form-data")
            self.assertEqual(r.get_json()["soft"][0]["code"], "blurry")                  # the page is told the photo was carried on
            self.assertEqual(r.get_json()["ok"], True)

    def test_the_pair_check_carries_on_per_photo(self):
        self.login()
        seen = {}

        def fake(data, side, level=False, hint=None, lenient=False):
            seen[side] = lenient
            return measures()
        with mock.patch.object(gr, "ml_grade_photo", side_effect=fake):
            r = self.c.post("/grade-check", data={"front": (io.BytesIO(jpeg()), "f.jpg"), "back": (io.BytesIO(jpeg()), "b.jpg"), "front_lenient": "1"}, content_type="multipart/form-data")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(seen, {"front": True, "back": False})

    def test_unseen_corners_reach_the_browser(self):
        self.login()
        res = {"ok": False, "problems": [{"code": "corners_cut", "text": "x"}], "outline": [[0, 0], [1, 0], [1, 1], [0, 1]], "unseen": ["top left"]}
        with mock.patch.object(gr, "ml_grade_photo", return_value=res):
            r = self.c.post("/grade-photo", data={"image": (io.BytesIO(jpeg()), "p.jpg"), "side": "front"}, content_type="multipart/form-data")
        self.assertEqual(r.get_json()["unseen"], ["top left"])

    def test_bad_hints_are_dropped_not_errors(self):
        for bad in ("nope", "[[0,0]]", "[[5,5],[6,5],[6,6],[5,6]]", "[[0,0],[1,0],[1,1],[\"a\",1]]", "[[NaN,0],[1,0],[1,1],[0,1]]", "x" * 400, "{}"):
            self.assertEqual(self.sent(hint=bad)[1], None, bad)

    def test_leveled_fields_reach_the_browser(self):
        self.login()
        res = dict(measures(), leveled=True, tilt=14.2, flat="data:image/jpeg;base64,AA==")
        with mock.patch.object(gr, "ml_grade_photo", return_value=res):
            r = self.c.post("/grade-photo", data={"image": (io.BytesIO(jpeg()), "p.jpg"), "side": "front", "level": "1"}, content_type="multipart/form-data")
        j = r.get_json()
        self.assertTrue(j["leveled"])
        self.assertEqual(j["tilt"], 14.2)
        self.assertTrue(j["flat"].startswith("data:image/jpeg"))

    def test_the_pair_check_passes_each_photos_hint(self):
        self.login()
        calls = []

        def fake(data, side, level=False, hint=None):
            calls.append((side, level, hint))
            return measures()
        with mock.patch.object(gr, "ml_grade_photo", side_effect=fake):
            self.c.post("/grade-check", data={"front": (io.BytesIO(jpeg()), "f.jpg"), "back": (io.BytesIO(jpeg()), "b.jpg"), "level": "1",
                                              "front_hint": "[[0.1,0.1],[0.9,0.1],[0.9,0.9],[0.1,0.9]]"}, content_type="multipart/form-data")
        by = {c[0]: c for c in calls}
        self.assertTrue(by["front"][1] and by["back"][1])
        self.assertIsNotNone(by["front"][2])
        self.assertIsNone(by["back"][2])


if __name__ == "__main__":
    unittest.main()


class AdjustRouteTest(unittest.TestCase):
    setUp = RoutesTest.setUp
    login = RoutesTest.login
    GOOD = {"outer": {"left": 40, "top": 40, "right": 670, "bottom": 920}, "inner": {"left": 62, "top": 64, "right": 648, "bottom": 896}}

    def post(self, body):
        return self.c.post("/grade-adjust", json=body)

    def side(self, **kw):
        m = measures()
        m.pop("ok", None)
        return dict({"measure": m, "lines": self.GOOD, "size": [710, 960]}, **kw)

    def test_needs_login(self):
        self.assertEqual(self.post({"front": self.side()}).status_code, 401)

    def test_good_lines_recompute_the_grade_with_centering_set_by_the_person(self):
        self.login()
        r = self.post({"front": self.side(), "back": self.side()})
        self.assertEqual(r.status_code, 200)
        c = r.get_json()["result"]["subscores"]["centering"]
        self.assertIn("Centering set by you", c["text"])

    def test_measurements_only_no_photo_needed(self):
        self.login()
        self.assertEqual(self.post({"front": {"measure": self.side()["measure"]}}).status_code, 200)

    def test_nonsense_lines_are_refused_politely(self):
        self.login()
        bad = {"outer": self.GOOD["outer"], "inner": {"left": 30, "top": 64, "right": 648, "bottom": 896}}
        for body in ({"front": self.side(lines=bad)}, {"front": self.side(lines="x")}, {"front": {"measure": "x", "lines": self.GOOD}},
                     {"front": self.side(size=None)}, {}, {"front": 5}, {"front": self.side(size=[float("nan"), 1])}):
            r = self.post(body)
            self.assertIn(r.status_code, (400,), body)

    def test_too_big_a_request_is_refused(self):
        self.login()
        r = self.c.post("/grade-adjust", data="x" * 300_000, content_type="application/json")
        self.assertEqual(r.status_code, 413)

    def test_gate_carries_the_editor_and_the_numbers_for_adjusting(self):
        self.login()
        res = dict(measures(), editor={"image": "data:image/jpeg;base64,AA==", "size": [710, 960], "outer": {}, "inner": {}, "measured": True}, annotated="x")
        with mock.patch.object(gr, "ml_grade_photo", return_value=res):
            r = self.c.post("/grade-photo", data={"image": (io.BytesIO(jpeg()), "p.jpg"), "side": "front"}, content_type="multipart/form-data")
        body = r.get_json()
        self.assertIn("editor", body)
        self.assertIn("centering", body["measure"])
        self.assertNotIn("annotated", body["measure"])


class AnswersRouteTest(unittest.TestCase):
    GOOD = AdjustRouteTest.GOOD
    setUp = RoutesTest.setUp
    login = RoutesTest.login
    side = AdjustRouteTest.side

    def grade(self, answers=None):
        body = {"front": self.side(), "back": self.side()}
        if answers is not None:
            body["answers"] = answers
        return self.c.post("/grade-adjust", json=body)

    def test_skipping_is_the_same_as_before(self):
        self.login()
        self.assertEqual(self.grade().get_json(), self.grade({}).get_json())

    def test_an_answer_lowers_the_surface_and_says_so(self):
        self.login()
        base = self.grade().get_json()["result"]
        r = self.grade({"front": {"scratches": "deep"}}).get_json()["result"]
        self.assertEqual(r["subscores"]["surface"]["score"], 5)
        self.assertLessEqual(r["grade"], base["grade"])
        self.assertEqual(r["subscores"]["surface"]["source"]["you"], 5)

    def test_nonsense_answers_are_a_400(self):
        self.login()
        for bad in ("x", {"front": {"scratches": "huge"}}, {"top": {}}):
            self.assertEqual(self.grade(bad).status_code, 400, bad)
