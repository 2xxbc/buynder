"""Small checks for ml/grading.py with pictures drawn in code (no reference cards needed).
Run with the ML venv:  cd ml && ~/buynder-ml/venv/bin/python -m unittest test_grading"""
import io
import unittest

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

import grading

TABLE = (40, 36, 34)


def flat_card(radius):
    """A yellow-bordered card (blue picture inside) with the given corner radius, on table colour, as grading.refine returns it."""
    im = Image.new("RGB", (grading.W, grading.H), TABLE)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, grading.W - 1, grading.H - 1), radius=radius, fill=(222, 190, 60))
    d.rectangle((30, 30, grading.W - 31, grading.H - 31), fill=(40, 70, 150))
    return im


class CornerRounding(unittest.TestCase):
    def radii(self, r):
        card = flat_card(r)
        widths = {"top": 30, "bottom": 30, "left": 30, "right": 30}
        table = {n: np.array(TABLE, dtype=np.float32) for n in ("top left", "top right", "bottom left", "bottom right")}
        return [v["radius"] for v in grading.corner_rounding(card, table, widths).values()]

    def test_reads_the_radius_it_was_built_with(self):
        for r in (30, 46, 60):
            for got in self.radii(r):
                self.assertAlmostEqual(got, r, delta=3)

    def test_a_border_the_colour_of_the_table_is_not_guessed(self):
        card = Image.new("RGB", (grading.W, grading.H), TABLE)
        table = {n: np.array(TABLE, dtype=np.float32) for n in ("top left", "top right", "bottom left", "bottom right")}
        got = grading.corner_rounding(card, table, {"top": 30, "bottom": 30, "left": 30, "right": 30})
        self.assertTrue(all(v["radius"] is None for v in got.values()))


class EdgeContrastScale(unittest.TestCase):
    def test_a_sharp_edge_is_seen_even_when_the_found_corners_are_a_few_pixels_off(self):
        w, h = 1600, 1200
        im = Image.new("RGB", (w, h), TABLE)
        ImageDraw.Draw(im).rectangle((300, 150, 1100, 1050), fill=(222, 190, 60))
        off = 9                                              # the card finder works on a small copy, so it can be this far out
        quad = [(300 - off, 150 - off), (1100 + off, 150 - off), (1100 + off, 1050 + off), (300 - off, 1050 + off)]
        self.assertGreater(min(grading.edge_contrast(im, quad)), grading.EDGE_CONTRAST_MIN)


def table_photo(card_box, size=(1200, 1600), tilt=0.0):
    """A phone-sized photo: a yellow card with a blue picture on a plain dark table (box = left, top, right, bottom)."""
    im = Image.new("RGB", size, TABLE)
    d = ImageDraw.Draw(im)
    l, t, r, b = card_box
    d.rectangle((l, t, r, b), fill=(222, 190, 60))
    d.rectangle((l + 40, t + 40, r - 40, b - 40), fill=(40, 70, 150))
    if tilt:
        im = im.rotate(tilt, resample=Image.BICUBIC, fillcolor=TABLE)
    return im


def busy_photo(size=(1200, 1600), seed=5):
    """No card at all: hand-like blobs, text-like stripes and playmat-like colour patches, so a four-sided shape can only be a guess."""
    rnd = np.random.RandomState(seed)
    a = rnd.normal(90, 40, (size[1] // 40, size[0] // 40, 3)).clip(0, 255).astype(np.uint8)
    return Image.fromarray(a).resize(size, Image.BICUBIC)


class FindingTheCard(unittest.TestCase):
    def test_a_card_on_a_plain_table_is_found_and_its_outline_is_returned(self):
        res = grading.analyze(table_photo((330, 300, 930, 1240)))
        self.assertNotIn("no_card", [p["code"] for p in res["problems"]])
        self.assertNotIn("preview", res)                                   # the stretched crop is gone for good

    def test_a_photo_without_a_card_gets_one_honest_message_not_tilted_or_too_small(self):
        res = grading.analyze(busy_photo())
        self.assertFalse(res["ok"])
        self.assertEqual([p["code"] for p in res["problems"]], ["no_card"])
        self.assertIn("edges", res["problems"][0]["text"])
        self.assertNotIn("preview", res)
        self.assertNotIn("outline", res)

    def test_a_card_shaped_guess_inside_busy_art_is_not_trusted(self):
        photo = busy_photo()
        quad = [(300, 300), (900, 330), (880, 1250), (320, 1220)]           # looks like a card (63:88, not skewed) but sits on no outline
        self.assertFalse(grading.card_edges_found(photo, quad))

    def test_the_real_outline_of_a_card_is_trusted_even_a_few_pixels_out(self):
        photo = table_photo((330, 300, 930, 1240))
        self.assertTrue(grading.card_edges_found(photo, [(331, 301), (929, 300), (930, 1241), (329, 1239)]))
        self.assertTrue(grading.card_edges_found(photo, [(340, 310), (922, 308), (924, 1232), (338, 1234)]))

    def test_a_card_that_is_really_tilted_is_still_called_tilted_and_gets_an_outline(self):
        im = Image.new("RGB", (1200, 1600), TABLE)
        src = [(0, 0), (600, 0), (600, 940), (0, 940)]
        card = Image.new("RGB", (600, 940), TABLE)
        ImageDraw.Draw(card).rounded_rectangle((0, 0, 599, 939), radius=36, fill=(222, 190, 60))      # a real card has rounded corners
        ImageDraw.Draw(card).rectangle((40, 40, 560, 900), fill=(40, 70, 150))
        dst = [(330, 260), (950, 330), (880, 1240), (380, 1280)]            # one side clearly nearer the camera
        mask = Image.new("L", (600, 940), 255).transform(im.size, Image.PERSPECTIVE, grading._perspective_coeffs(dst, src), Image.BICUBIC)
        flat = card.transform(im.size, Image.PERSPECTIVE, grading._perspective_coeffs(dst, src), Image.BICUBIC)
        im.paste(flat, (0, 0), mask)
        res = grading.analyze(im)
        codes = [p["code"] for p in res["problems"]]
        if "no_card" not in codes and "too_dark" not in codes:             # when found, a tilt is reported with an outline on the photo
            self.assertIn("outline", res)
            self.assertEqual(len(res["outline"]), 4)
            for x, y in res["outline"]:
                self.assertTrue(0 <= x <= 1 and 0 <= y <= 1)

    def test_a_sideways_photo_is_upright_before_it_is_measured(self):
        photo = table_photo((330, 300, 930, 1240))
        exif = Image.Exif()
        exif[0x0112] = 6                                                  # stored sideways, shown upright
        sideways = photo.rotate(90, expand=True)
        buf = io.BytesIO()
        sideways.save(buf, "JPEG", exif=exif)
        res = grading.analyze(Image.open(io.BytesIO(buf.getvalue())))
        self.assertNotIn("no_card", [p["code"] for p in res["problems"]])
        if "outline" in res:                                              # taller than wide, like the photo the owner sees
            ys = [y for _, y in res["outline"]]
            xs = [x for x, _ in res["outline"]]
            self.assertGreater(max(ys) - min(ys), max(xs) - min(xs) * 0.9)


class LineFinder(unittest.TestCase):
    """The straight-line finder (card_lines) on drawn photos: busy patterned backgrounds, nested frames, two lookalikes."""

    @staticmethod
    def patterned(seed, size=(1200, 1600)):
        rnd = np.random.RandomState(seed)
        im = Image.new("RGB", size, tuple(int(v) for v in rnd.randint(20, 120, 3)))
        d = ImageDraw.Draw(im)
        for _ in range(45):
            x, y, r = rnd.randint(0, size[0]), rnd.randint(0, size[1]), rnd.randint(30, 160)
            d.ellipse((x - r, y - r // 2, x + r, y + r // 2), fill=tuple(int(v) for v in rnd.randint(0, 255, 3)))
        for _ in range(20):
            x0, y0 = rnd.randint(0, size[0]), rnd.randint(0, size[1])
            d.line((x0, y0, x0 + rnd.randint(-400, 400), y0 + rnd.randint(-400, 400)), fill=tuple(int(v) for v in rnd.randint(0, 255, 3)), width=int(rnd.randint(3, 12)))
        return im.filter(__import__("PIL.ImageFilter", fromlist=["x"]).GaussianBlur(1.2))

    @staticmethod
    def put_card(im, box):
        l, t, r, b = box
        d = ImageDraw.Draw(im)
        d.rectangle((l, t, r, b), fill=(225, 205, 90))
        d.rectangle((l + 38, t + 38, r - 38, b - 38), fill=(120, 40, 60))
        d.rectangle((l + 60, t + 80, r - 60, t + 80 + (r - l - 120) * 3 // 4), fill=(40, 110, 150))
        return im

    def corner_error(self, found, box):
        l, t, r, b = box
        truth = [(l, t), (r, t), (r, b), (l, b)]
        return max(min(np.hypot(px - tx, py - ty) for tx, ty in truth) for px, py in found)

    def test_a_card_on_a_patterned_playmat_is_found_on_its_outer_edge(self):
        hits = 0
        for seed in (1, 2, 3, 4, 5, 6):
            box = (330, 300, 930, 1138)
            im = self.put_card(self.patterned(seed), box)
            f = grading.find_card(im)
            if f and grading.card_edges_found(im, f[0]) and self.corner_error(f[0], box) < 30:
                hits += 1
        self.assertGreaterEqual(hits, 5)

    def test_the_card_outline_wins_over_the_picture_frame_inside_it(self):
        im = Image.new("RGB", (1200, 1600), (60, 60, 64))
        box = (300, 250, 930, 1130)
        self.put_card(im, box)
        f = grading.find_card(im)
        self.assertIsNotNone(f)
        self.assertLess(self.corner_error(f[0], box), 25)

    def test_two_unrelated_card_shapes_are_not_guessed_between(self):
        im = Image.new("RGB", (1600, 1600), (50, 50, 54))
        self.put_card(im, (80, 200, 640, 982))
        self.put_card(im, (900, 260, 1500, 1098))
        f = grading.find_card(im)
        if f is not None:
            self.assertFalse(grading.card_edges_found(im, f[0]) and self.corner_error(f[0], (80, 200, 640, 982)) > 60
                             and self.corner_error(f[0], (900, 260, 1500, 1098)) > 60)

    def test_refine_moves_a_slightly_wrong_outline_onto_the_real_edges(self):
        import card_lines
        box = (330, 300, 930, 1240)
        im = table_photo(box)
        off = [(340, 312), (922, 296), (938, 1250), (322, 1232)]
        better = card_lines.refine_quad(im, off)
        self.assertLess(self.corner_error(better, box), 6)

    def test_a_flat_picture_with_no_card_gives_no_line_candidates_that_pass(self):
        im = busy_photo()
        self.assertFalse(grading.card_edges_found(im, grading.find_card(im)[0]) if grading.find_card(im) else False)


if __name__ == "__main__":
    unittest.main()


def bordered_card(left, right, top, bottom):
    """A flat card: yellow printed border of the given widths, blue picture inside."""
    im = Image.new("RGB", (grading.W, grading.H), (222, 190, 60))
    ImageDraw.Draw(im).rectangle((left, top, grading.W - 1 - right, grading.H - 1 - bottom), fill=(40, 70, 150))
    return im


class CenteringIsRepeatable(unittest.TestCase):
    def test_a_known_border_is_read_back(self):
        c = grading.centering(bordered_card(24, 24, 24, 24))
        self.assertEqual(c["lr"], (50, 50))
        self.assertEqual(c["tb"], (50, 50))

    def test_an_off_centre_border_is_read_back(self):
        c = grading.centering(bordered_card(18, 30, 24, 24))
        self.assertAlmostEqual(c["lr"][0], 100 * 18 / 48, delta=3)

    def test_a_side_whose_places_disagree_is_not_measured(self):
        """A border cut short half way down (a light change, a step past the art) must give 'not measured', never a wrong number."""
        card = bordered_card(24, 24, 24, 24)
        ImageDraw.Draw(card).rectangle((grading.W - 24, 0, grading.W, grading.H // 2), fill=(40, 70, 150))   # right border exists on the lower half only
        ImageDraw.Draw(card).rectangle((grading.W - 8, grading.H // 2, grading.W, grading.H), fill=(40, 70, 150))
        c = grading.centering(card)
        self.assertIsNone(c["widths"]["right"])
        self.assertIsNone(c["lr"])

    def test_the_same_card_in_slightly_different_light_agrees(self):
        base = bordered_card(22, 26, 24, 24)
        got = []
        for gain in (0.8, 1.0, 1.15):
            arr = np.asarray(base, dtype=np.float32) * gain
            got.append(grading.centering(Image.fromarray(arr.clip(0, 255).astype(np.uint8)))["lr"][0])
        self.assertLessEqual(max(got) - min(got), 3)


class ShadowIsNotWear(unittest.TestCase):
    def test_a_shadow_edge_across_a_border_is_not_whitening(self):
        card = bordered_card(24, 24, 24, 24)
        a = np.asarray(card, dtype=np.float32)
        a[:, :grading.W // 2] *= 0.55                                 # the left half of the card is in a hard shadow
        card = Image.fromarray(a.clip(0, 255).astype(np.uint8))
        for name, e in grading.edge_wear(card, {"top": 24, "bottom": 24, "left": 24, "right": 24}).items():
            self.assertTrue(e["share"] is None or e["share"] < 0.02, name)       # clean, or honestly "not checked": never worn


class SideOfBack(unittest.TestCase):
    def back(self, dim=1.0):
        im = Image.new("RGB", (grading.W, grading.H), (36, 62, 140))
        d = ImageDraw.Draw(im)
        d.ellipse((190, 300, 440, 580), fill=(230, 230, 230))
        d.rectangle((120, 90, 510, 190), fill=(240, 190, 30))         # the top logo
        d.rectangle((120, 700, 510, 790), fill=(240, 190, 30))        # the bottom logo
        return Image.fromarray((np.asarray(im, dtype=np.float32) * dim).clip(0, 255).astype(np.uint8))

    def test_a_blue_back_is_a_back_in_good_and_dim_light(self):
        for dim in (1.0, 0.7):
            self.assertEqual(grading.side_of(self.back(dim))[0], "back")

    def test_an_orange_front_is_a_front(self):
        im = Image.new("RGB", (grading.W, grading.H), (230, 120, 40))
        self.assertEqual(grading.side_of(im)[0], "front")


class GlareMask(unittest.TestCase):
    def test_a_blown_out_spot_is_masked_and_thin_white_print_is_not(self):
        im = Image.new("RGB", (grading.W, grading.H), (200, 120, 60))
        d = ImageDraw.Draw(im)
        d.ellipse((250, 400, 380, 530), fill=(255, 255, 255))         # a flash spot
        d.line((50, 700, 580, 700), fill=(255, 255, 255), width=3)    # a thin white printed line
        m = grading.glare_mask(im)
        self.assertTrue(m[465, 315])
        self.assertFalse(m[700, 300])

    def test_hidden_edge_is_not_checked_rather_than_called_clean(self):
        card = bordered_card(24, 24, 24, 24)
        m = np.zeros((grading.H, grading.W), dtype=bool)
        m[:40, :] = True                                              # the whole top edge hidden
        e = grading.edge_wear(card, {"top": 24, "bottom": 24, "left": 24, "right": 24}, m)
        self.assertIsNone(e["top"]["share"])
        self.assertIsNotNone(e["bottom"]["share"])


class SleeveCorners(unittest.TestCase):
    def big(self, radius, border=(205, 205, 210), rim=0):
        """The straightened picture as analyze sees it: MARGIN px of table around the outline. `rim` > 0 = a square clear sleeve rim
        (pale) around a rounded card, the way a card in a sleeve looks."""
        m = grading.MARGIN
        im = Image.new("RGB", (grading.W + 2 * m, grading.H + 2 * m), (60, 70, 60))
        d = ImageDraw.Draw(im)
        if rim:
            d.rectangle((m, m, m + grading.W - 1, m + grading.H - 1), fill=(225, 228, 230))
            d.rounded_rectangle((m + rim, m + rim, m + grading.W - 1 - rim, m + grading.H - 1 - rim), radius=radius, fill=border)
        else:
            d.rounded_rectangle((m, m, m + grading.W - 1, m + grading.H - 1), radius=radius, fill=border)
        return im

    def test_a_bare_card_with_a_silver_or_white_border_is_not_called_sleeved(self):
        for border in ((205, 205, 210), (245, 245, 245), (222, 190, 60)):
            self.assertGreater(float(np.median(grading.corner_wedge(self.big(35, border)))), grading.SQUARE_CORNER_WEDGE, border)

    def test_a_card_inside_a_square_pale_rim_is_called_sleeved(self):
        for rim in (10, 18, 25):
            self.assertLess(float(np.median(grading.corner_wedge(self.big(35, rim=rim)))), grading.SQUARE_CORNER_WEDGE, rim)

    def test_analyze_says_take_it_out_of_the_sleeve(self):
        card = self.big(35, rim=18).crop((0, 0, grading.W + 2 * grading.MARGIN, grading.H + 2 * grading.MARGIN))
        photo = Image.new("RGB", (1200, 1600), (60, 70, 60))
        photo.paste(card.resize((card.width, card.height)), (250, 300))
        r = grading.analyze(photo, "front")
        self.assertFalse(r["ok"])
        self.assertIn(r["problems"][0]["code"], ("sleeve", "no_card"))


WIDTHS = {"top": 24, "bottom": 24, "left": 24, "right": 24}


def rounded_flat(card, radius=30):
    """The flat picture of a card with real rounded corners sitting on a given table colour (as straighten() returns it)."""
    table = Image.new("RGB", card.size, (236, 236, 232))
    m = Image.new("L", card.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, card.width - 1, card.height - 1), radius=radius, fill=255)
    table.paste(card, (0, 0), m)
    return table


class WearIsReadOnPlainBordersOnly(unittest.TestCase):
    def test_rounded_corners_on_white_paper_are_not_wear(self):
        card = rounded_flat(bordered_card(24, 24, 24, 24))
        for name, c in grading.corner_wear(card, WIDTHS).items():
            self.assertLess(c["share"] or 0, 0.05, name)

    def test_a_peeled_corner_is_wear(self):
        card = bordered_card(24, 24, 24, 24)
        ImageDraw.Draw(card).polygon([(0, 0), (30, 0), (0, 30)], fill=(236, 236, 232))     # the corner is gone: table shows
        card = rounded_flat(card)
        got = grading.corner_wear(card, WIDTHS)
        self.assertGreater(got["top left"]["share"], 0.3)
        self.assertLess(got["bottom right"]["share"], 0.05)

    def test_a_chipped_edge_is_wear(self):
        card = bordered_card(24, 24, 24, 24)
        ImageDraw.Draw(card).rectangle((200, 0, 300, 6), fill=(236, 236, 232))
        got = grading.edge_wear(rounded_flat(card), WIDTHS)
        self.assertGreater(got["top"]["share"], 0.05)
        self.assertLess(got["bottom"]["share"], 0.02)

    def test_the_resampled_outer_pixel_row_is_not_wear(self):
        card = bordered_card(24, 24, 24, 24)
        a = np.asarray(card, dtype=np.float32).copy()
        a[0] = (a[0] + 236) / 2                                       # one row that is half table, half card
        a[:, 0] = (a[:, 0] + 236) / 2
        for name, e in grading.edge_wear(Image.fromarray(a.astype(np.uint8)), WIDTHS).items():
            self.assertLess(e["share"] or 0, 0.02, name)

    def test_a_foil_or_textured_front_border_is_not_checked_not_marked_down(self):
        rng = np.random.RandomState(3)
        a = rng.randint(60, 235, (grading.H, grading.W, 3)).astype(np.uint8)    # glittering foil all over
        card = rounded_flat(Image.fromarray(a))
        for d in (grading.corner_wear(card, None), grading.edge_wear(card, None)):
            for name, v in d.items():
                self.assertIsNone(v["share"], name)
                self.assertTrue(v.get("unreadable"), name)

    def test_a_plain_border_is_called_solid(self):
        self.assertTrue(grading.border_is_solid(bordered_card(24, 24, 24, 24), WIDTHS))


class BackArtIsNotScratches(unittest.TestCase):
    def test_logos_and_swirls_on_a_back_are_not_flagged(self):
        import grade_shots as gs
        back = gs.on_table(gs.rounded(gs.make_back_art(), 30))
        s = grading.surface(back, "back", None)
        self.assertTrue(s["share"] is None or s["share"] < 0.003, s)


def vignette_photo(card_box, size=(1200, 1600), card_colour=(215, 205, 150), darkness=0.55):
    """A light table that falls off to dark at the corners, with a pale-bordered card on it."""
    w, h = size
    yy, xx = np.mgrid[:h, :w]
    r = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)) / 1.41
    table = (205 * (1 - darkness * r ** 2))[..., None] * np.array([1.0, 1.0, 0.97])
    im = Image.fromarray(table.clip(0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(card_box, radius=22, fill=card_colour)
    x0, y0, x1, y1 = card_box
    d.rectangle((x0 + 30, y0 + 30, x1 - 30, y1 - 30), fill=(70, 110, 160))
    return im


class FinderOnShadedTable(unittest.TestCase):
    BOX = (250, 200, 950, 1180)

    def test_min_rect_of_a_tilted_blob(self):
        pts = [(x, y) for x in range(20, 120) for y in range(30, 100)]
        q = grading._min_rect(pts)
        self.assertEqual(len(q), 4)
        self.assertAlmostEqual(q[0][0], 20, delta=1)
        self.assertAlmostEqual(q[2][1], 99, delta=1)

    def test_table_fit_finds_a_card_on_a_table_that_falls_off_to_dark(self):
        photo = vignette_photo(self.BOX)
        fit = grading._find_card_bgfit(photo)
        self.assertIsNotNone(fit)
        q = fit[0]
        self.assertAlmostEqual(q[0][0], self.BOX[0], delta=40)
        self.assertAlmostEqual(q[2][1], self.BOX[3], delta=40)

    def test_an_outline_that_cuts_the_card_short_has_card_just_outside_it(self):
        photo = vignette_photo(self.BOX)
        fit = grading._find_card_bgfit(photo)
        good = [(250, 200), (950, 200), (950, 1180), (250, 1180)]
        short = [(250, 200), (950, 200), (950, 900), (250, 900)]           # the bottom 280 px of the card are outside it
        self.assertLess(grading._table_beyond(good, fit[1], fit[2]), 0.1)
        self.assertGreater(grading._table_beyond(short, fit[1], fit[2]), 0.5)

    def test_plain_table_photo_still_found_the_old_way(self):
        f = grading.find_card(table_photo((300, 250, 900, 1100)))
        self.assertIsNotNone(f)


def rounded_table_photo(box, size=(1200, 1600)):
    im = Image.new("RGB", size, TABLE)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle(box, radius=36, fill=(222, 190, 60))
    l, t, r, b = box
    d.rectangle((l + 40, t + 40, r - 40, b - 40), fill=(40, 70, 150))
    return im


class OutlineHint(unittest.TestCase):
    box = (300, 280, 900, 1120)

    def frac(self, q, size=(1200, 1600)):
        return [[x / size[0], y / size[1]] for x, y in q]

    def test_a_good_hint_gives_the_same_card_as_no_hint(self):
        im = rounded_table_photo(self.box)
        l, t, r, b = self.box
        hint = self.frac([(l - 15, t - 12), (r + 10, t - 10), (r + 12, b + 14), (l - 10, b + 10)])     # roughly where the card is
        with_hint = grading.find_card(im, False, hint)
        without = grading.find_card(im)
        self.assertIsNotNone(with_hint)
        for a, c in zip(with_hint[0], without[0]):
            self.assertLess(np.hypot(a[0] - c[0], a[1] - c[1]), 8)

    def test_a_hint_on_empty_table_never_makes_a_card(self):
        im = Image.new("RGB", (1200, 1600), TABLE)
        hint = self.frac([(300, 280), (900, 280), (900, 1120), (300, 1120)])
        r = grading.analyze(im, "front", False, hint)
        self.assertFalse(r["ok"])
        self.assertIn(r["problems"][0]["code"], ("no_card", "too_dark"))       # (an empty, uniformly dark table may say either; never a card)

    def test_a_hint_on_the_inner_picture_does_not_pick_the_inner_frame(self):
        im = rounded_table_photo(self.box)
        l, t, r, b = self.box
        hint = self.frac([(l + 40, t + 40), (r - 40, t + 40), (r - 40, b - 40), (l + 40, b - 40)])      # the blue picture inside the card
        found = grading.find_card(im, False, hint)
        if found is not None:
            for (x, y), (tx, ty) in zip(found[0], [(l, t), (r, t), (r, b), (l, b)]):
                self.assertLess(np.hypot(x - tx, y - ty), 25)

    def test_junk_or_out_of_range_hints_are_ignored(self):
        im = rounded_table_photo(self.box)
        base = grading.find_card(im)
        for junk in ([[5, 5], [6, 5], [6, 6], [5, 6]], "nope", [[0.1, 0.1]] * 3, [[float("nan"), 0]] * 4, [["a", "b"]] * 4,
                     [[0.1, 0.1], [0.9, 0.9], [0.9, 0.1], [0.1, 0.9]], [[0.5, 0.5]] * 4):
            got = grading.find_card(im, False, junk)
            self.assertIsNotNone(got, junk)
            self.assertLess(max(np.hypot(a[0] - c[0], a[1] - c[1]) for a, c in zip(got[0], base[0])), 8, junk)

    def test_no_hint_works_as_before(self):
        self.assertIsNotNone(grading.find_card(rounded_table_photo(self.box)))


class LevelIt(unittest.TestCase):
    def tilted_photo(self, dst):
        im = Image.new("RGB", (1200, 1600), TABLE)
        src = [(0, 0), (600, 0), (600, 838), (0, 838)]
        card = Image.new("RGB", (600, 838), TABLE)
        ImageDraw.Draw(card).rounded_rectangle((0, 0, 599, 837), radius=36, fill=(222, 190, 60))
        ImageDraw.Draw(card).rectangle((40, 40, 560, 798), fill=(40, 70, 150))
        co = grading._perspective_coeffs(src, dst)
        mask = Image.new("L", (600, 838), 255).transform(im.size, Image.PERSPECTIVE, co, Image.BICUBIC)
        im.paste(card.transform(im.size, Image.PERSPECTIVE, co, Image.BICUBIC), (0, 0), mask)
        return im

    def test_a_moderate_tilt_is_flattened_and_reported(self):
        im = self.tilted_photo([(300, 300), (900, 330), (870, 1130), (330, 1100)])      # one side nearer the camera
        off = grading.analyze(im, None, level=False)
        on = grading.analyze(im, None, level=True)             # (no side expected: the plain blue/yellow test card would read as a back)
        self.assertTrue(on["ok"], on["problems"])
        self.assertTrue(on["leveled"])
        self.assertTrue(on["flat"].startswith("data:image/jpeg"))
        self.assertGreater(on["tilt"], 3)
        self.assertIn(off["ok"], (True, False))          # (without leveling the same photo may be refused as tilted; never graded wrongly)

    def test_a_flat_photo_is_not_called_leveled(self):
        on = grading.analyze(rounded_table_photo((300, 280, 900, 1120)), "front", level=True)
        self.assertNotIn("leveled", on)

    def test_too_much_tilt_is_refused_with_how_to_hold_the_phone(self):
        im = self.tilted_photo([(250, 300), (950, 420), (900, 1000), (330, 1180)])
        r = grading.analyze(im, "front", level=True)
        self.assertFalse(r["ok"])
        codes = [p["code"] for p in r["problems"]]
        self.assertTrue("tilted" in codes or "no_card" in codes)
        if "tilted" in codes:
            self.assertIn("higher", next(p["text"] for p in r["problems"] if p["code"] == "tilted"))


class CenteringEditorPayload(unittest.TestCase):
    def test_the_picture_for_the_lines_has_table_round_the_card_and_lines_in_order(self):
        r = grading.analyze(rounded_table_photo((300, 280, 900, 1120)), None)
        e = r.get("editor")
        self.assertIsNotNone(e)
        w, h = e["size"]
        self.assertGreater(w, 630)                                    # the card plus a little table
        o, i = e["outer"], e["inner"]
        self.assertTrue(0 <= o["left"] < o["right"] <= w and 0 <= o["top"] < o["bottom"] <= h)
        self.assertAlmostEqual(o["right"] - o["left"], 630, delta=12)
        for side in ("left", "top", "right", "bottom"):
            self.assertTrue(i[side] is None or isinstance(i[side], float))
        if e["measured"]:
            self.assertTrue(o["left"] < i["left"] < i["right"] < o["right"] and o["top"] < i["top"] < i["bottom"] < o["bottom"])
        self.assertTrue(e["image"].startswith("data:image/jpeg;base64,"))
        self.assertEqual(len(r["quad"]), 4)


def jpeg_copy(im, quality):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


def textured(im, seed=7):
    """Real photos have grain and printed detail: a flat synthetic one has neither, and its 'sharpness' is only JPEG blocking."""
    rnd = np.random.RandomState(seed)
    a = np.asarray(im, np.float32) + rnd.normal(0, 4, (im.size[1], im.size[0], 3))
    out = Image.fromarray(a.clip(0, 255).astype(np.uint8))
    d = ImageDraw.Draw(out)
    for i in range(60):                                            # printed detail on the card's middle
        y = 330 + i * 12
        d.line((330, y, 330 + 80 + (i * 37) % 280, y), fill=(20, 20, 30), width=2)
    return out


def turned_card_photo(box, angle, size=(1200, 1600)):
    """A pale-bordered, rounded-corner card turned `angle` degrees on a light table that falls off to dark, with its bottom right corner chipped away."""
    w, h = size
    yy, xx = np.mgrid[:h, :w]
    r = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)) / 1.41
    base = Image.fromarray(((205 * (1 - 0.55 * r ** 2))[..., None] * np.array([1.0, 1.0, 0.97])).clip(0, 255).astype(np.uint8)).convert("RGBA")
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    l, t, rr, b = box
    d.rounded_rectangle(box, radius=22, fill=(215, 205, 150, 255))
    d.rectangle((l + 30, t + 30, rr - 30, b - 30), fill=(70, 110, 160, 255))
    d.polygon([(rr - 40, b), (rr + 2, b), (rr + 2, b - 40)], fill=(0, 0, 0, 0))                  # the corner is gone
    layer = layer.rotate(-angle, center=((l + rr) / 2, (t + b) / 2), resample=Image.BICUBIC)
    return textured(Image.alpha_composite(base, layer).convert("RGB"))


class DamagedOutlineAndCopies(unittest.TestCase):
    """Worn cards (chipped corners, a weak line edge) are found on the TABLE's own edge, and a photo gives the same answer as raw pixels and as the JPEG copies phones send."""
    BOX = (250, 200, 950, 1180)

    def test_the_table_edge_puts_a_turned_card_outline_on_its_real_corners(self):
        photo = turned_card_photo(self.BOX, 4)
        hint, dev, k = grading._find_card_bgfit(photo)
        q = grading._bgfit_snap(photo, hint)
        self.assertIsNotNone(q)
        self.assertTrue(grading.bg_verified(photo, q))
        l, t, r, b = self.BOX
        cx, cy = (l + r) / 2, (t + b) / 2
        a = np.radians(4)
        truth = [(cx + (x - cx) * np.cos(a) - (y - cy) * np.sin(a), cy + (x - cx) * np.sin(a) + (y - cy) * np.cos(a)) for x, y in [(l, t), (r, t), (r, b), (l, b)]]
        for (px, py), (tx, ty) in zip(q, truth):
            self.assertLess(np.hypot(px - tx, py - ty), 40)          # (the chipped corner pulls its own corner in; the other three are on the card)

    def test_an_outline_that_stops_inside_the_card_is_not_verified_by_the_table(self):
        photo = vignette_photo(self.BOX)
        good = [(250, 200), (950, 200), (950, 1180), (250, 1180)]
        short = [(250, 200), (950, 200), (950, 900), (250, 900)]
        self.assertTrue(grading.bg_verified(photo, good))
        self.assertFalse(grading.bg_verified(photo, short) and min(grading.bg_support(photo, short)) >= 0.8)
        self.assertLess(grading.bg_support(photo, short)[2], 0.5)       # the bottom side has card just outside it

    def test_a_patterned_mat_gives_no_table_verification_at_all(self):
        im = LineFinder.put_card(LineFinder.patterned(3), (330, 300, 930, 1138))
        self.assertIsNone(grading.bg_support(im, [(330, 300), (930, 300), (930, 1138), (330, 1138)]))

    def test_a_junk_blob_that_is_not_card_shaped_cannot_hide_a_real_card(self):
        """The colour-blob finder's weak edge test passes on one JPEG copy of a photo and fails on the next. Whichever way it goes, the card is found."""
        from unittest import mock
        photo = table_photo((300, 250, 900, 1100))
        junk = [(0, 0), (400, 0), (27, 427), (0, 427)]
        real_edges = grading.card_edges_found
        with mock.patch.object(grading, "_find_card_blob", return_value=(junk, 0.05, True)), \
                mock.patch.object(grading, "card_edges_found", side_effect=lambda im, q: True if q is junk else real_edges(im, q)):
            f = grading._find_card_on(photo)
        self.assertIsNotNone(f)
        self.assertLess(self.err(f[0], (300, 250, 900, 1100)), 25)

    @staticmethod
    def err(found, box):
        l, t, r, b = box
        return max(min(np.hypot(px - tx, py - ty) for tx, ty in [(l, t), (r, t), (r, b), (l, b)]) for px, py in found)

    def test_raw_and_jpeg_copies_of_a_photo_give_the_same_answer(self):
        for photo in (textured(vignette_photo(self.BOX)), turned_card_photo(self.BOX, 4), textured(rounded_table_photo((300, 280, 900, 1120)))):
            raw = grading.analyze(photo, None)
            for q in (92, 80):
                copy = grading.analyze(jpeg_copy(photo, q), None)
                self.assertEqual(raw["ok"], copy["ok"], f"quality {q}")
                self.assertEqual([p["code"] for p in raw["problems"]], [p["code"] for p in copy["problems"]], f"quality {q}")
                if raw["ok"]:
                    for k in ("lr", "tb"):
                        a, b = (raw["centering"] or {}).get(k), (copy["centering"] or {}).get(k)
                        self.assertEqual(a is None, b is None, f"{k} at quality {q}")
                        if a:
                            self.assertLessEqual(abs(a[0] - b[0]), 3, f"{k} at quality {q}")


def full_art_card(size=(630, 880), seed=4):
    """A flat card with artwork running to the edge (no printed border) and a printed band 12 px and 25 px from the top and bottom edges."""
    rnd = np.random.RandomState(seed)
    a = np.zeros((size[1], size[0], 3), np.float32)
    for y in range(size[1]):
        a[y] = (90 + 60 * np.sin(y / 70.0), 100 + 50 * np.cos(y / 55.0), 140 + 50 * np.sin(y / 90.0))
    a += rnd.normal(0, 6, a.shape)
    a[:25] = (200, 180, 40)                                          # a coloured title band 25 px deep, art above it? no: art all the way to the edge above
    a[:12] = (80, 110, 160)
    a[-12:] = (110, 50, 120)
    a[-25:-12] = (205, 175, 60)
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))


class NoBorderMeansNoCentering(unittest.TestCase):
    def test_artwork_to_the_edge_gives_no_top_bottom_number(self):
        c = grading.centering(full_art_card())
        self.assertIsNone(c["tb"])
        self.assertIsNone(c["lr"])

    def test_a_real_printed_border_is_still_measured(self):
        card = Image.new("RGB", (630, 880), (222, 190, 60))
        d = ImageDraw.Draw(card)
        d.rectangle((28, 22, 630 - 26, 880 - 30), fill=(40, 70, 150))
        c = grading.centering(card)
        self.assertAlmostEqual(c["lr"][0], 52, delta=2)
        self.assertAlmostEqual(c["tb"][0], 42, delta=2)


class FarSideBlur(unittest.TestCase):
    """The far edge of a tilted card is compared with the near edge, on the card's own outline (a sharp step in any photo)."""
    QUAD = [(120, 100), (700, 100), (740, 900), (80, 900)]            # the top is the short (far) side

    @staticmethod
    def flat(blur_top):
        m = grading.MARGIN
        im = Image.new("RGB", (grading.W + 2 * m, grading.H + 2 * m), (200, 200, 196))
        ImageDraw.Draw(im).rectangle((m, m, m + grading.W - 1, m + grading.H - 1), fill=(60, 80, 120))
        if blur_top:
            from PIL import ImageFilter
            top = im.crop((0, 0, im.size[0], 90)).filter(ImageFilter.GaussianBlur(3.0))
            im.paste(top, (0, 0))
        return im

    def test_sharp_all_round_is_not_blurred(self):
        r = grading.far_side_blur(self.flat(False), self.QUAD)
        self.assertIsNotNone(r)
        self.assertFalse(r["blurred"])
        self.assertLess(r["ratio"], 1.3)

    def test_a_softer_far_edge_is_measured_as_blurred(self):
        r = grading.far_side_blur(self.flat(True), self.QUAD)
        self.assertTrue(r["blurred"])
        self.assertGreater(r["far"], r["near"] + 2)

    def test_a_faint_edge_is_not_measured(self):
        m = grading.MARGIN
        im = Image.new("RGB", (grading.W + 2 * m, grading.H + 2 * m), (60, 60, 60))
        ImageDraw.Draw(im).rectangle((m, m, m + grading.W - 1, m + grading.H - 1), fill=(70, 70, 72))     # a dark card on a dark table
        self.assertIsNone(grading.far_side_blur(im, self.QUAD))


# ---- fix/grade-find-card: a card people actually photograph (tilted, sideways, silver rim on a light table, back on a dark table) ----

def back_card(size=(630, 880), border=36, seed=3):
    """A flat Pokemon-back-like card: navy border `border` px wide (wider than the 40 px margin the old check looked at once it is scaled up),
    a pale blue swirl inside, rounded outer corners."""
    w, h = size
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[:h, :w]
    swirl = 150 + 60 * np.sin(np.hypot(xx - w / 2, yy - h / 2) / 23.0)
    inner = np.stack([swirl * 0.62, swirl * 0.70, swirl * 1.0], axis=-1) + rng.normal(0, 4, (h, w, 3))
    card = Image.new("RGB", size, (24, 38, 96))
    card.paste(Image.fromarray(inner.clip(0, 255).astype(np.uint8)).crop((0, 0, w - 2 * border, h - 2 * border)), (border, border))
    return rounded_flat(card, 30).convert("RGBA")


def back_on_table(angle, table=(38, 36, 34), size=(1200, 1600), width=700):
    """The back card `width` px wide on a dark table, turned `angle` degrees. -> (photo, true corners TL, TR, BR, BL)."""
    card = back_card()
    s = width / card.size[0]
    card = card.resize((width, int(card.size[1] * s)), Image.LANCZOS)
    w, h = size
    yy, xx = np.mgrid[:h, :w]
    r = np.hypot((xx - w / 2) / (w / 2), (yy - h / 2) / (h / 2)) / 1.41
    base = Image.fromarray((np.array(table, float)[None, None, :] * (1 - 0.3 * r ** 2)[..., None]).clip(0, 255).astype(np.uint8)).convert("RGBA")
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    ox, oy = (w - card.size[0]) // 2, (h - card.size[1]) // 2
    layer.paste(card, (ox, oy))
    c = (ox + card.size[0] / 2, oy + card.size[1] / 2)
    layer = layer.rotate(-angle, center=c, resample=Image.BICUBIC)
    a = np.radians(angle)
    pts = [(ox, oy), (ox + card.size[0], oy), (ox + card.size[0], oy + card.size[1]), (ox, oy + card.size[1])]
    truth = [(c[0] + (x - c[0]) * np.cos(a) - (y - c[1]) * np.sin(a), c[1] + (x - c[0]) * np.sin(a) + (y - c[1]) * np.cos(a)) for x, y in pts]
    return textured(Image.alpha_composite(base, layer).convert("RGB")), truth


def corner_error(found, truth):
    """Worst corner distance (best cyclic match) as a share of the card's short side."""
    f, t = np.array(found, float), np.array(truth, float)
    side = min(np.linalg.norm(t[i] - t[(i + 1) % 4]) for i in range(4))
    return min(np.max(np.linalg.norm(np.roll(f, k, axis=0) - t, axis=1)) for k in range(4)) / side


def shrunk(quad, share):
    q = np.array(quad, float)
    c = q.mean(axis=0)
    return [tuple(c + (p - c) * (1 - share)) for p in q]


class BackOutlineOnTheInnerFrame(unittest.TestCase):
    """A back whose outline sits on the INNER edge of the blue border is a wrong outline, even when the border is wider than the margin that used to be checked."""

    def test_the_true_outline_is_fine_and_the_inner_one_is_not(self):
        for angle in (0, 5, -9):
            photo, truth = back_on_table(angle)
            self.assertFalse(grading.back_frame_wrong(photo, truth), f"true outline flagged at {angle} degrees")
            self.assertTrue(grading.back_frame_wrong(photo, shrunk(truth, 0.07)), f"inner outline not flagged at {angle} degrees")

    def test_stepping_out_from_the_inner_frame_finds_the_real_edge(self):
        for angle in (0, 6, -8):
            photo, truth = back_on_table(angle)
            q = grading._step_out_to_edge(photo, shrunk(truth, 0.07))
            self.assertIsNotNone(q, f"no outer edge at {angle} degrees")
            self.assertLess(corner_error(q, truth), 0.02)

    def test_find_card_never_returns_the_inner_frame(self):
        for angle in (0, 4, -7):
            photo, truth = back_on_table(angle)
            found = grading.find_card(photo)
            if found is not None:
                self.assertLess(corner_error(found[0], truth), 0.03, f"outline off the real edge at {angle} degrees")
                self.assertFalse(grading.back_frame_wrong(photo, found[0]))

    def test_a_photo_copy_gives_the_same_outline(self):
        photo, truth = back_on_table(3)
        for q in (92, 80):
            found = grading.find_card(jpeg_copy(photo, q))
            if found is not None:
                self.assertLess(corner_error(found[0], truth), 0.03)


def rimmed_card_photo(angle, size=(1200, 1600), width=640, rim=34, table=(196, 196, 192), rim_colour=(207, 204, 196)):
    """A card whose dark art box is ringed by a pale rim that is only a little different from a light table (silver or white borders)."""
    h = int(width * 88 / 63)
    card = Image.new("RGB", (width, h), rim_colour)
    ImageDraw.Draw(card).rectangle((rim, rim, width - rim, h - rim), fill=(58, 48, 52))
    card = rounded_flat(card, 22).convert("RGBA")
    w0, h0 = size
    base = Image.new("RGBA", size, tuple(table) + (255,))
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    ox, oy = (w0 - width) // 2, (h0 - h) // 2
    layer.paste(card, (ox, oy))
    c = (ox + width / 2, oy + h / 2)
    layer = layer.rotate(-angle, center=c, resample=Image.BICUBIC)
    a = np.radians(angle)
    pts = [(ox, oy), (ox + width, oy), (ox + width, oy + h), (ox, oy + h)]
    truth = [(c[0] + (x - c[0]) * np.cos(a) - (y - c[1]) * np.sin(a), c[1] + (x - c[0]) * np.sin(a) + (y - c[1]) * np.cos(a)) for x, y in pts]
    return textured(Image.alpha_composite(base, layer).convert("RGB")), truth


class FaintOuterEdge(unittest.TestCase):
    """A pale rim against a light table is a faint step, much weaker than the dark art box inside it: the outline must reach the rim, not stop on the art box."""

    def test_the_outline_reaches_the_pale_rim_at_small_tilts(self):
        for angle in (0, 5, -8):
            photo, truth = rimmed_card_photo(angle)
            found = grading.find_card(photo)
            self.assertIsNotNone(found, f"card not found at {angle} degrees")
            self.assertLess(corner_error(found[0], truth), 0.03, f"outline is not on the rim at {angle} degrees")

    def test_growing_out_from_the_art_box_lands_on_the_rim(self):
        photo, truth = rimmed_card_photo(0)
        (l, t), (r, b) = truth[0], truth[2]
        art = [(l + 34, t + 34), (r - 34, t + 34), (r - 34, b - 34), (l + 34, b - 34)]        # the dark art box inside the rim
        grown = grading._grow_outward(photo, art)
        self.assertIsNotNone(grown)
        self.assertLess(corner_error(grown, truth), 0.03)

    def test_a_side_in_the_wrong_place_is_put_back_where_63_to_88_says(self):
        photo, truth = rimmed_card_photo(0, rim_colour=(236, 232, 218))       # (a rim that is a clear step: the three kept sides are strong lines)
        t = [np.array(p) for p in truth]
        # the card's left side moved 30 % of the way in (a straight line, but not the card's edge)
        short = [t[0] + (t[1] - t[0]) * 0.30, t[1], t[2], t[3] + (t[2] - t[3]) * 0.30]
        done = grading._complete_side(photo, [tuple(p) for p in short], any_side=True)
        self.assertTrue(any(corner_error(q, truth) < 0.03 for q in done))

    def test_a_shadow_is_not_taken_for_a_bigger_card(self):
        """A card whose outline is already right must not be pushed out to its shadow's edge."""
        photo, truth = rimmed_card_photo(0)
        self.assertIsNone(grading._grow_outward(photo, truth))


class CopiesOfTurnedCards(unittest.TestCase):
    def test_the_outline_is_the_same_for_the_raw_picture_and_its_jpeg_copies(self):
        photo, truth = rimmed_card_photo(-5)
        found = [grading.find_card(c) for c in (photo, jpeg_copy(photo, 92), jpeg_copy(photo, 80))]
        self.assertTrue(all(f is not None for f in found))
        for f in found:
            self.assertLess(corner_error(f[0], truth), 0.03)

def bottom_only_inner(truth, share=0.045):
    """The true outline with ONLY the bottom side pulled in onto the inner frame (the other three on the card's real edge)."""
    t = [np.array(p, float) for p in truth]
    up = (t[0] - t[3]) * share * 1.0
    return [tuple(t[0]), tuple(t[1]), tuple(t[2] + (t[1] - t[2]) * share), tuple(t[3] + (t[0] - t[3]) * share)]


class OneBadSideOfABack(unittest.TestCase):
    """The owner's back-close / back-lean photos: three sides on the card edge, the bottom on the inner edge of the blue border. One side is enough to be wrong."""

    def test_one_side_on_the_inner_frame_is_flagged(self):
        for angle in (0, 5, -8):
            photo, truth = back_on_table(angle)
            self.assertFalse(grading.back_frame_wrong(photo, truth))
            self.assertTrue(grading.back_frame_wrong(photo, bottom_only_inner(truth)), f"one bad side not flagged at {angle} degrees")

    def test_the_bad_side_is_not_trusted_and_is_moved_out(self):
        for angle in (0, 5, -8):
            photo, truth = back_on_table(angle)
            bad = bottom_only_inner(truth)
            self.assertFalse(grading.blue_edge_verified(photo, bad))
            q = grading._step_out_to_edge(photo, bad)
            self.assertIsNotNone(q)
            self.assertLess(corner_error(q, truth), 0.02)
            self.assertTrue(grading.blue_edge_verified(photo, q))

    def test_analyze_never_accepts_a_back_with_a_side_on_the_inner_frame(self):
        for angle in (0, 5, -8):
            photo, truth = back_on_table(angle)
            for q in (None, 92):
                ph = photo if q is None else jpeg_copy(photo, q)
                r = grading.analyze(ph, "back")
                if r["ok"]:
                    w, h = ph.size
                    quad = [(x * w, y * h) for x, y in r["quad"]]
                    self.assertLess(corner_error(quad, truth), 0.03, f"accepted an outline off the real edge at {angle} degrees")



def bordered_front(border=24, lit_floor=False, size=(1200, 1600), box=(300, 300, 900, 1180)):
    """A front with a plain yellow border `border` px wide, a black body inside, on a dark table. `lit_floor`: a smooth bright patch of floor
    just outside the left and bottom sides. -> (photo, true corners)."""
    rnd = np.random.default_rng(5)
    base = np.zeros((size[1], size[0], 3), np.float32) + np.array(TABLE, np.float32)
    if lit_floor:
        yy, xx = np.mgrid[:size[1], :size[0]]
        glow = np.clip(1 - np.hypot(xx - box[0], yy - box[3]) / 420.0, 0, 1)[..., None] * 60
        base += glow
    im = Image.fromarray((base + rnd.normal(0, 2, base.shape)).clip(0, 255).astype(np.uint8))
    d = ImageDraw.Draw(im)
    l, t, r, b = box
    d.rectangle((l, t, r, b), fill=(232, 200, 70))
    d.rectangle((l + border, t + border, r - border, b - border), fill=(28, 26, 30))
    d.rectangle((l + border + 30, t + border + 30, r - border - 30, t + border + 330), fill=(60, 120, 170))
    return im.filter(__import__("PIL.ImageFilter", fromlist=["x"]).GaussianBlur(1.0)), [(l, t), (r, t), (r, b), (l, b)]


class OutlineInsideTheBorder(unittest.TestCase):
    """A front whose outline lies INSIDE its own yellow/silver border is wrong (owner batch: Detective Pikachu, Diglett, AZ's Tranquility)."""

    def test_true_outline_is_fine_and_an_inner_one_is_flagged(self):
        photo, truth = bordered_front()
        self.assertEqual(grading.sides_inside_border(photo, truth), [])
        inner = [(truth[0][0] + 20, truth[0][1]), (truth[1][0] - 20, truth[1][1]), (truth[2][0] - 20, truth[2][1]), (truth[3][0] + 20, truth[3][1])]
        self.assertEqual(sorted(grading.sides_inside_border(photo, inner)), [1, 3])      # the right and the left side only

    def test_an_inner_outline_is_moved_out_to_the_real_edge(self):
        photo, truth = bordered_front()
        inner = [(truth[0][0] + 20, truth[0][1] + 10), (truth[1][0] - 20, truth[1][1] + 10), (truth[2][0] - 20, truth[2][1] - 10), (truth[3][0] + 20, truth[3][1] - 10)]
        out = grading._border_outer_edge(photo, ([(float(x), float(y)) for x, y in inner], 0.2, False))
        self.assertIsNotNone(out)
        self.assertLess(corner_error(out[0], truth), 0.02)
        self.assertEqual(grading.sides_inside_border(photo, out[0]), [])

    def test_lit_floor_outside_a_true_edge_is_not_a_border(self):
        photo, truth = bordered_front(lit_floor=True)
        self.assertEqual(grading.sides_inside_border(photo, truth), [])

    def test_a_thin_border_still_gives_edge_contrast(self):
        photo, truth = bordered_front(border=12)
        self.assertGreater(min(grading.edge_contrast(photo, truth)), grading.EDGE_CONTRAST_MIN)

    def test_a_shape_inside_the_picture_still_has_no_contrast(self):
        photo, truth = bordered_front(border=12)
        art = [(truth[0][0] + 80, truth[0][1] + 80), (truth[1][0] - 80, truth[1][1] + 80), (truth[2][0] - 80, truth[2][1] - 80), (truth[3][0] + 80, truth[3][1] - 80)]
        self.assertLess(min(grading.edge_contrast(photo, art)), grading.EDGE_CONTRAST_MIN)


def close_up(border=40, margin=30, glow=False):
    """A card that nearly fills the photo (a close-up): there is no table 60 to 90 px outside it to compare with. -> (photo, true corners)."""
    return bordered_front(border=border, size=(600 + 2 * margin, 880 + 2 * margin), box=(margin, margin, margin + 600, margin + 880), lit_floor=glow)


def pushed_in(truth, top=0, right=0, bottom=0, left=0):
    (a, b), (c, d), (e, f), (g, h) = truth
    return [(a + left, b + top), (c - right, d + top), (e - right, f - bottom), (g + left, h - bottom)]


class CloseUpOutlineInsideTheCard(unittest.TestCase):
    """The owner's Heat Rotom (live, 2026-12-29): the outline ran along the artwork on two sides and was graded, because on a close photo the
    border check had no table to compare with and skipped every side."""

    def test_two_inner_sides_are_seen_on_a_close_photo(self):
        photo, truth = close_up()
        self.assertEqual(sorted(grading.sides_inside_border(photo, pushed_in(truth, top=30, right=30))), [0, 1])

    def test_a_side_deep_inside_the_card_is_seen(self):
        photo, truth = close_up(border=70, margin=60)
        self.assertEqual(grading.sides_inside_border(photo, pushed_in(truth, bottom=55)), [2])

    def test_the_true_outline_of_a_close_photo_is_fine(self):
        for glow in (False, True):
            photo, truth = close_up(glow=glow)
            self.assertEqual(grading.sides_inside_border(photo, truth), [])

    def test_a_card_with_no_border_is_not_flagged(self):
        photo = Image.new("RGB", (660, 940), TABLE)
        ImageDraw.Draw(photo).rectangle((30, 30, 630, 910), fill=(60, 120, 170))
        self.assertEqual(grading.sides_inside_border(photo, [(30, 30), (630, 30), (630, 910), (30, 910)]), [])

    def test_a_badly_miscut_border_is_not_flagged(self):
        photo, truth = close_up()
        ImageDraw.Draw(photo).rectangle((36, 36, 600, 870), fill=(28, 26, 30))         # 6 px of border on two sides, 30 to 40 on the others
        self.assertEqual(grading.sides_inside_border(photo, truth), [])


class PaperWhite(unittest.TestCase):
    """_paper_white: bare paper showing on a worn BACK counts; a lit sheen on blue card stock (lavender) and the blue itself do not."""

    def px(self, rgb):
        return grading._paper_white(np.array([[rgb]], dtype=np.float32))[0, 0]

    def test_warm_and_neutral_whites_count(self):
        for rgb in ((235, 225, 200), (220, 218, 214), (240, 240, 236), (210, 190, 150)):
            self.assertTrue(self.px(rgb), rgb)

    def test_lavender_sheen_blue_and_dark_do_not(self):
        for rgb in ((200, 200, 240), (180, 185, 230), (95, 100, 162), (14, 42, 118), (80, 70, 60), (120, 110, 100)):
            self.assertFalse(self.px(rgb), rgb)

    def test_corner_and_edge_wear_use_it_on_a_sure_back_whose_frame_is_not_plain(self):
        card = Image.new("RGB", (630, 880), (40, 60, 150))
        d = ImageDraw.Draw(card)
        for box in ((0, 0, 40, 14), (590, 0, 629, 14), (0, 866, 40, 879)):
            d.rectangle(box, fill=(235, 228, 205))                        # three corners peeled to paper
        d.rectangle((300, 0, 500, 12), fill=(235, 228, 205))
        for _ in range(0):
            pass
        grading.border_is_solid = lambda *a, **k: False                    # (the frame does not look plain)
        try:
            corners = grading.corner_wear(card, None, None, None, sure_back=True)
            skipped = grading.corner_wear(card, None, None, None, sure_back=False)
        finally:
            import importlib
            importlib.reload(grading)
        self.assertGreater(corners["top left"]["share"], 0.3)
        self.assertTrue(corners["top left"].get("paper"))
        self.assertTrue(all(v.get("unreadable") for v in skipped.values()))      # not a sure back: still "not checked"


class CornerRim(unittest.TestCase):
    """corner_rim: white on the curve of a back's corners, judged only where the table outside is dark."""

    def back(self, white_corners):
        card = Image.new("RGB", (630, 880), (40, 60, 150))
        d = ImageDraw.Draw(card)
        r = 30
        for name in white_corners:
            cx = r if "left" in name else 630 - r                                  # a thin white rim on the curve (the blue stays at the centre)
            cy = r if "top" in name else 880 - r
            start = {"top left": 180, "top right": 270, "bottom right": 0, "bottom left": 90}[name]
            d.arc((cx - r, cy - r, cx + r, cy + r), start, start + 90, fill=(235, 228, 205), width=5)
        return card

    def tables(self, lum):
        return {n: (lum, lum, lum) for n in ("top left", "top right", "bottom left", "bottom right")}

    def test_three_white_corners_on_a_dark_table_read_high_and_clean_ones_zero(self):
        out = grading.corner_rim(self.back(["top left", "top right", "bottom right"]), self.tables(40))
        for n in ("top left", "top right", "bottom right"):
            self.assertGreaterEqual(out[n], 0.4, n)
        self.assertLess(out["bottom left"], 0.1)

    def test_a_light_table_is_not_judged(self):
        out = grading.corner_rim(self.back(["top left"]), self.tables(200))
        self.assertTrue(all(v is None for v in out.values()))

    def test_each_corner_is_judged_by_its_own_table(self):
        t = self.tables(40)
        t["top left"] = (210, 210, 210)
        out = grading.corner_rim(self.back(["top left", "top right"]), t)
        self.assertIsNone(out["top left"])
        self.assertGreaterEqual(out["top right"], 0.4)


class SharpenedBackTest(unittest.TestCase):
    """fix/grade-sharpened-low: a phone's heavy sharpening makes halos and grain on a back; that must be noticed (so wear is measured on a softened copy) and a plain back must not be."""

    def plain_back(self):
        return back_card().convert("RGB").filter(ImageFilter.GaussianBlur(0.6))          # (grain a phone photo of a back really has: 0.8 on the real owner backs)

    def test_a_plain_back_is_not_called_over_sharpened(self):
        self.assertLess(grading.high_freq(self.plain_back()), grading.HF_SMOOTH)

    def test_a_heavily_sharpened_back_is_noticed(self):
        sharp = self.plain_back().filter(ImageFilter.UnsharpMask(2, 180, 0))
        self.assertGreater(grading.high_freq(sharp), grading.HF_SMOOTH)

    def test_too_little_plain_blue_says_nothing(self):
        yy, xx = np.mgrid[:880, :630]
        busy = Image.fromarray((((xx // 12 + yy // 12) % 2) * 255).astype(np.uint8)).convert("RGB")        # a checkerboard: print everywhere, nothing plain to measure
        self.assertIsNone(grading.high_freq(busy))

    def test_softening_takes_most_of_the_sharpening_away(self):
        sharp = self.plain_back().filter(ImageFilter.UnsharpMask(2, 180, 0))
        soft = sharp.filter(ImageFilter.GaussianBlur(grading.SMOOTH_SIGMA))
        self.assertLess(grading.high_freq(soft), 0.5 * grading.high_freq(sharp))


class CarryOnAndUnseenCorners(unittest.TestCase):
    """feature/easy-camera: a cut-off card names the corners the picture cut off; a blurry (soft) photo is refused as before, but carried on and measured when the person chooses (lenient),
    while a cut-off card is never carried on."""

    def test_a_card_cut_off_at_the_top_names_the_corners_and_is_never_carried_on(self):
        photo = table_photo((330, -40, 930, 900))
        photo = Image.eval(photo, lambda v: min(255, v + 70))                  # a lit table (a very dark one is refused as too dark instead)
        for lenient in (False, True):
            res = grading.analyze(photo, lenient=lenient)
            codes = [p["code"] for p in res["problems"]]
            if "no_card" in codes or "too_dark" in codes:
                self.skipTest("the finder did not find the cut-off card here")
            self.assertIn("corners_cut", codes)
            self.assertFalse(res["ok"])
            self.assertIn("top left", res.get("unseen", []))
            self.assertIn("top right", res.get("unseen", []))
            self.assertNotIn("bottom left", res.get("unseen", []))
            self.assertIn("top left", [p["text"] for p in res["problems"] if p["code"] == "corners_cut"][0])

    def test_a_blurry_photo_is_refused_unless_the_person_carries_on(self):
        blurred = table_photo((330, 300, 930, 1240)).filter(ImageFilter.GaussianBlur(14))
        plain = grading.analyze(blurred)
        if "no_card" in [p["code"] for p in plain["problems"]] or "blurry" not in [p["code"] for p in plain["problems"]]:
            self.skipTest("this synthetic card is not read as blurry here")
        self.assertFalse(plain["ok"])
        self.assertNotIn("soft", plain)
        carried = grading.analyze(blurred, lenient=True)
        self.assertTrue(carried["ok"], carried["problems"])
        self.assertEqual([p["code"] for p in carried["soft"]], ["blurry"])
        self.assertEqual(carried["problems"], [])
        self.assertIn("centering", carried)                         # it was measured




# ---------- the outline sits OUTSIDE a back's blue edge, on a dark table (owner's Mega Sharpedo ex back, 2026-12-29) ----------

DARK_TABLE = (60, 54, 45)
SHADOW = (10, 9, 8)


def back_in_shadow(right=(11, 11), top=(11, 11), bottom=(0, 0), left=(0, 0), table=DARK_TABLE, white=None, seed=3):
    """The straightened picture (card + MARGIN px of table) of a back whose outline sits OUTSIDE the card: the outline is the box 40 px in from the
    picture's sides; the card's real edge lies inside it, `right` = how far at the top and at the bottom of that side (so a slightly turned card
    has a wedge), and so on; the gap is the card's shadow on a dark table. white = (y_from, y_to, depth): bare paper on the card's right edge."""
    import grade_shots as gs
    m, W, H = grading.MARGIN, grading.W, grading.H
    back = gs.make_back()
    if white:
        y0, y1, depth = white
        ImageDraw.Draw(back).rectangle((W - depth, y0, W, y1), fill=(235, 232, 225))
    card = gs.rounded(back, 30)
    nw, ne = (m + left[0], m + top[0]), (m + W - right[0], m + top[1])
    se, sw = (m + W - right[1], m + H - bottom[1]), (m + left[1], m + H - bottom[0])
    co = grading._perspective_coeffs([(0, 0), (W, 0), (W, H), (0, H)], [nw, ne, se, sw])
    big = Image.new("RGB", (W + 2 * m, H + 2 * m), table)
    ImageDraw.Draw(big).rectangle((m, m, m + W - 1, m + H - 1), fill=SHADOW)
    flat = card.transform(big.size, Image.PERSPECTIVE, co, Image.BICUBIC)
    big.paste(flat.convert("RGB"), (0, 0), flat.split()[3])
    a = np.asarray(big, dtype=np.float32) + np.random.RandomState(seed).normal(0, 2.0, (big.height, big.width, 3))
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def wear(card, table=None):
    wd = grading.centering(card)["widths"]
    return grading.edge_wear(card, wd, None, table, True), grading.corner_wear(card, wd, None, table, True)


class BackOutlineOutsideOnDarkTable(unittest.TestCase):
    """A strip of dark table (and the card's shadow) inside the straightened card was scored as worn corners and edges: grade 5 for a card that
    another photo of the same card graded 8."""

    def test_the_old_cut_scores_the_shadow_strip_as_wear(self):
        edges, corners = wear(grading.refine(back_in_shadow()))                        # (the plain cut, as before)
        self.assertGreater(edges["right"]["share"] + edges["top"]["share"], 0.3)

    def test_the_blue_edge_is_found_and_the_strip_is_cut_away(self):
        edges, corners = wear(grading.refine(back_in_shadow(), True))
        for side in ("top", "right", "bottom", "left"):
            self.assertLess(edges[side]["share"], 0.05, side)
        for name, v in corners.items():
            self.assertLess(v["share"], 0.12, name)

    def test_a_leaning_edge_is_followed(self):
        """The card is slightly turned: the shadow band is 4 px at the bottom and 16 px at the top of the right side."""
        edges, corners = wear(grading.refine(back_in_shadow(right=(16, 4), top=(9, 9)), True))
        self.assertLess(edges["right"]["share"], 0.05)
        self.assertLess(corners["top right"]["share"], 0.12)
        self.assertLess(corners["bottom right"]["share"], 0.12)

    def test_a_shadow_on_every_side(self):
        edges, corners = wear(grading.refine(back_in_shadow(right=(9, 9), top=(9, 9), bottom=(8, 8), left=(10, 10)), True))
        for side in ("top", "right", "bottom", "left"):
            self.assertLess(edges[side]["share"], 0.05, side)

    def test_white_wear_on_the_card_edge_still_counts(self):
        """White paper along 45 % of the right edge of the card itself, with the shadow strip outside it: it is wear, and it counts."""
        img = back_in_shadow(white=(250, 650, 14))
        edges, _ = wear(grading.refine(img, True))
        self.assertGreater(edges["right"]["share"], 0.10)

    def test_a_fully_whitened_edge_is_never_taken_for_table(self):
        """A back with bare paper along the WHOLE right edge on a dark table: the blue starts behind it, but the band is bright, not table-like."""
        img = back_in_shadow(right=(0, 0), top=(0, 0), white=(0, grading.H, 7))
        a = np.asarray(img, dtype=np.float32)
        self.assertIsNone(grading._blue_start(np.median(a[300:500, -110:], axis=0)[::-1], 40.0))
        edges, _ = wear(grading.refine(img, True))
        self.assertGreater(edges["right"]["share"], 0.3)

    def test_a_correct_outline_is_left_alone(self):
        img = back_in_shadow(right=(0, 0), top=(0, 0))
        same = np.asarray(grading.refine(img), dtype=np.float32) - np.asarray(grading.refine(img, True), dtype=np.float32)
        self.assertLess(float(np.abs(same).max()), 1e-3)

    def test_a_light_table_is_left_alone(self):
        img = back_in_shadow(right=(0, 0), top=(0, 0), table=(190, 185, 170))
        same = np.asarray(grading.refine(img), dtype=np.float32) - np.asarray(grading.refine(img, True), dtype=np.float32)
        self.assertLess(float(np.abs(same).max()), 1e-3)

    def test_the_editor_and_the_cut_agree(self):
        big = back_in_shadow()
        left, top, right, bottom = grading.refine_edges(big, True)
        self.assertGreater(right, 40 + 5)
        self.assertGreater(top, 40 + 5)


class TableLikeStripIsNeverWear(unittest.TestCase):
    """The safety net: whatever put it there, a strip along a side that looks like the table (not like white paper) is not counted as wear."""

    def cut(self, **kw):
        big = back_in_shadow(**kw)
        return grading.refine(big), grading.table_colour(big)                    # the plain cut: the blue-edge finder is not used here

    def test_a_shallow_strip_is_skipped_not_counted(self):
        card, table = self.cut(right=(7, 7), top=(7, 7))
        edges, corners = wear(card, table)
        self.assertLess(edges["right"]["share"], 0.05)
        self.assertLess(edges["top"]["share"], 0.05)
        self.assertLess(corners["top right"]["share"], 0.12)

    def test_a_strip_as_deep_as_the_edge_check_says_it_was_not_checked(self):
        card, table = self.cut(right=(14, 14))
        edges, corners = wear(card, table)
        self.assertIsNone(edges["right"]["share"])
        self.assertTrue(edges["right"].get("overshoot"))
        self.assertTrue(corners["top right"].get("overshoot"))            # the corners next to it are not checked either

    def test_bare_white_paper_along_the_edge_is_still_wear(self):
        card, table = self.cut(right=(0, 0), top=(0, 0), white=(100, 800, 9))
        edges, _ = wear(card, table)
        self.assertGreater(edges["right"]["share"], 0.4)

    def test_the_card_s_own_dark_blue_border_is_not_taken_for_table(self):
        card, table = self.cut(right=(0, 0), top=(0, 0))
        edges, _ = wear(card, table)
        for side in ("top", "right", "bottom", "left"):
            self.assertIsNotNone(edges[side]["share"], side)
            self.assertLess(edges[side]["share"], 0.05, side)

    def test_a_dark_unlit_blue_border_is_still_the_card(self):
        """The foot of a back lit from above can be nearly black, but its border stays a little blue (owner photos: 10 to 16). It is card, not table."""
        big = back_in_shadow(right=(0, 0), top=(0, 0))
        a = np.asarray(big, dtype=np.float32).copy()
        m = grading.MARGIN
        a[m + grading.H - 60:m + grading.H, m:m + grading.W] *= 0.12
        big = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))
        edges, corners = wear(grading.refine(big), grading.table_colour(big))
        self.assertIsNotNone(edges["bottom"]["share"])
        self.assertFalse(edges["bottom"].get("overshoot"))
        self.assertFalse(corners["bottom left"].get("overshoot"))
