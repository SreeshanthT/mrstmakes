"""Line art: a black drawing and frame over a white honeycomb mesh, printed in two colours (#308), ported from the
honeycomb app's tests (commit 4136eff). rembg is never called: `prepare` gets a ready cut-out."""
import io
import zipfile
from pathlib import Path

import numpy as np
from django.test import SimpleTestCase
from PIL import Image, ImageDraw

from apps.honeycomb import engine
from apps.honeycomb.tests.test_engine import synthetic_cutout, synthetic_photo


class LineSettingsTests(SimpleTestCase):
    """Settings only: numpy and PIL, so these run everywhere."""

    def test_style_and_line_settings_are_clamped(self):
        self.assertEqual(engine.clean_settings({})["style"], "honeycomb")
        s = engine.clean_settings({"style": "line", "lines": 5, "weight": -1, "mesh": 99})
        self.assertEqual((s["style"], s["lines"], s["weight"], s["mesh"]), ("line", 1.0, 0.0, 11.0))
        self.assertEqual(engine.clean_settings({"style": "<script>"})["style"], "honeycomb")

    def test_more_lines_lowers_the_threshold(self):
        self.assertEqual(engine.line_threshold({"lines": 0.0}), 204)
        self.assertEqual(engine.line_threshold({"lines": 1.0}), 38)
        self.assertGreater(engine.line_threshold({"lines": 0.3}), engine.line_threshold({"lines": 0.7}))

    def test_line_stats_count_strokes_inside_the_art(self):
        spec = engine.make_spec("hexagon", 180, 208, 12)
        aw, ah = spec["art"]
        g = engine.LINE_STEP
        full = np.ones((int(np.ceil(ah / g)), int(np.ceil(aw / g))), np.uint8)
        cells = engine.mesh_cells(spec, 4.5)
        stats = engine.line_stats(full, cells, spec)
        # every square inside the hexagon counts: the area of the hexagon, to the grid's rounding
        self.assertAlmostEqual(stats["black_mm2"], stats["art_mm2"], delta=stats["art_mm2"] * 0.01)
        self.assertEqual(engine.line_stats(np.zeros_like(full), cells, spec)["black_mm2"], 0)
        self.assertGreater(stats["frame_mm2"], 0)
        # the mesh walls are a part of the art: 0.9 mm walls of 4.5 mm cells, about a third
        self.assertTrue(0.25 * stats["art_mm2"] < stats["mesh_mm2"] < 0.45 * stats["art_mm2"], stats)
        finer = engine.line_stats(full, engine.mesh_cells(spec, 3.5), spec)
        self.assertGreater(finer["mesh_mm2"], stats["mesh_mm2"])  # smaller cells, more walls

    def test_the_mesh_covers_the_art_box(self):
        spec = engine.make_spec("rect", 120, 150, 12)
        cells = engine.mesh_cells(spec, 4.5)
        self.assertTrue(all(c.ri > 0 for c in cells))
        xs, ys = [c.x for c in cells], [c.y for c in cells]
        self.assertLessEqual(min(xs), 0.01)
        self.assertGreaterEqual(max(xs), 120)
        self.assertGreaterEqual(max(ys), 150)

    def test_the_hair_is_drawn_as_strands_like_a_pen_drawing(self):
        photo = synthetic_photo()
        rgb = np.array(photo)
        alpha = np.array(synthetic_cutout(photo))[..., 3] > 127
        gray = np.array(photo.convert("L")).astype(np.float32) / 255
        hair = np.zeros(alpha.shape, bool)
        hair[125:175, 230:370] = True  # well inside the dark cap, above the face
        grey_only = engine.ink_map(gray, alpha)
        self.assertGreater((grey_only[hair] >= 88).mean(), 0.9)  # without colour: a black mass
        pen = engine.ink_map(gray, alpha, rgb)
        inked = (pen[hair] >= 88).mean()
        self.assertTrue(0.05 < inked < 0.6, inked)  # with colour: separate strands, white between them
        self.assertTrue(np.array_equal(pen, engine.ink_map(gray, alpha, rgb)))  # the same photo, the same drawing
        self.assertGreater((pen[285:295, 235:265] >= 88).mean(), 0.5)  # the eyes still draw

    def test_a_skin_coloured_shirt_is_not_taken_for_the_face(self):
        # a pink shirt touching the face makes one big skin blob; its strands once covered the face and arms
        photo = synthetic_photo()
        ImageDraw.Draw(photo).ellipse((150, 420, 450, 900), fill=(225, 150, 160))
        rgb = np.array(photo)
        shirt = Image.new("L", photo.size, 0)
        ImageDraw.Draw(shirt).ellipse((150, 420, 450, 900), fill=255)
        alpha = (np.array(synthetic_cutout(photo))[..., 3] > 127) | (np.array(shirt) > 127)
        gray = np.array(photo.convert("L")).astype(np.float32) / 255
        self.assertIsNone(engine._head(rgb, alpha, gray))
        self.assertTrue(np.array_equal(engine.ink_map(gray, alpha, rgb), engine.ink_map(gray, alpha)))  # no strands
        plain = synthetic_photo()  # the head-and-shoulders without the shirt still finds its face
        self.assertIsNotNone(engine._head(np.array(plain), alpha, gray))

    def test_a_small_photo_draws_as_fine_as_a_big_one(self):
        # a small upload once drew with sub-pixel line scales: blobs instead of features
        with Image.open(Path(__file__).resolve().parents[1] / "reference" / "prepared.png") as image:
            la = np.array(image.convert("LA"))  # a real portrait, 450 px wide
        h, w = la.shape[:2]
        alpha = la[..., 1] > 127
        small = engine.ink_map(la[..., 0].astype(np.float32) / 255, alpha)
        self.assertEqual(small.shape, (h, w))
        self.assertFalse(small[~alpha].any())
        gray3 = np.array(Image.fromarray(la[..., 0]).resize((w * 3, h * 3), Image.BICUBIC)).astype(np.float32) / 255
        big = engine.ink_map(gray3, np.array(Image.fromarray(alpha).resize((w * 3, h * 3), Image.NEAREST)))
        shrunk = np.array(Image.fromarray(big).resize((w, h), Image.BOX)).astype(np.float32)
        diff = float(np.abs(small.astype(np.float32) - shrunk)[alpha].mean())
        self.assertLess(diff, 6, diff)  # the same drawing as from a three times bigger photo (15 before the fix)

    def test_strokes_are_traced_as_curves_not_grid_steps(self):
        g = engine.LINE_STEP
        ys, xs = np.mgrid[0:80, 0:80]
        r = 6.0  # mm
        mask = ((((xs + 0.5) * g - 10) ** 2 + ((ys + 0.5) * g - 10) ** 2) <= r * r).astype(np.uint8)
        steps, smooth = engine.mask_geometry(mask), engine.smooth_mask_geometry(mask)

        def turns(poly):  # (edge directions in 5 degree bins, sharpest turn between two edges)
            p = np.array(poly.exterior.coords)[:-1]
            d = np.roll(p, -1, axis=0) - p
            a = np.degrees(np.arctan2(d[:, 1], d[:, 0]))
            return len(set(np.round(a / 5).astype(int))), float(np.abs((np.roll(a, -1) - a + 180) % 360 - 180).max())

        # the grid's outline only runs at 0, 45 and 90 degrees, turning 45 degrees at a time
        self.assertLessEqual(turns(steps)[0], 8)
        directions, sharpest = turns(smooth)
        self.assertGreater(directions, 40)
        self.assertLess(sharpest, 25)
        self.assertLess(abs(smooth.area - np.pi * r * r), 0.02 * np.pi * r * r)  # same size, same place
        self.assertLess(smooth.symmetric_difference(steps).area, 0.1 * steps.area)

    def test_an_open_mesh_is_allowed_and_a_stroke_in_a_hole_is_bridged(self):
        from unittest import mock

        self.assertEqual(engine.clean_settings({"mesh": 9})["mesh"], 9.0)
        spec = engine.make_spec("rect", 120, 150, 12)
        cells = engine.mesh_cells(spec, 11)
        hole = min(cells, key=lambda c: (c.x - 60) ** 2 + (c.y - 75) ** 2)  # a cell in the middle of the art
        g = engine.LINE_STEP
        ys, xs = np.mgrid[0:int(150 / g), 0:int(120 / g)]
        mask = ((((xs + 0.5) * g - hole.x) ** 2 + ((ys + 0.5) * g - hole.y) ** 2) <= 1.5 ** 2).astype(np.uint8)
        kept = engine.line_geometry(mask, cells, spec)
        self.assertEqual(kept["dropped"], 0)
        self.assertGreater(kept["lines"].area, 5)  # the dot (about 7 mm2) is still there, tied to a wall
        with mock.patch.object(engine, "BRIDGE_MAX", 0):
            self.assertEqual(engine.line_geometry(mask, cells, spec)["dropped"], 1)


class LineArtTests(SimpleTestCase):
    """The full build: OpenCV, shapely, manifold3d and trimesh (the honeycomb worker image; CI)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        photo = synthetic_photo()
        cls.img = engine.prepare(photo, cutout=synthetic_cutout(photo))

    def test_line_art_prints_as_two_closed_colours(self):
        self.assertEqual(self.img.mode, "RGBA")
        for shape, w, h, orient in (("rect", 180, 225, "portrait"), ("rect", 228, 285, "landscape"),
                                    ("hexagon", 180, 208, "portrait")):
            spec = engine.make_spec(shape, w, h, 12, orient, "T")
            parts, preview, stats = engine.build_parts(self.img, {"style": "line", "lines": 0.8}, spec, "T")
            label = f"{shape} {w}x{h} {orient}"
            self.assertEqual(stats["style"], "line")
            self.assertEqual(stats["loose_bits_removed"], 0, label)
            self.assertEqual(stats["keyholes"], 2, label)
            for name, p in stats["parts"].items():
                self.assertTrue(p["watertight"], f"{label} {name}")
                self.assertLessEqual(max(p["bbox_mm"][:2]), 256, f"{label} {name} must fit the A1 bed")
            blacks = [n for n in parts if n.endswith("_black.stl")]
            whites = [n for n in parts if n.endswith("_white.stl")]
            self.assertEqual((len(blacks), len(whites)), (spec["panels"], spec["panels"]), label)
            if spec["panels"] == 2:
                self.assertIn("T_joiner_x2.stl", parts)
            data = engine.package(parts, preview, stats, spec)
            readme = zipfile.ZipFile(io.BytesIO(data)).read("README.txt").decode()
            self.assertIn("two colours", readme)
            mask = engine.line_mask(self.img, engine.clean_settings({"style": "line", "lines": 0.8}), spec)
            self.assertGreater(mask.mean(), 0.01, label)  # the drawing really is there

    def test_old_grey_uploads_get_an_ink_channel(self):
        la = Image.merge("LA", (self.img.getchannel("R"), self.img.getchannel("A")))
        up = engine.upgrade_prepared(la)
        self.assertEqual(up.mode, "RGBA")
        self.assertGreater(max(up.getchannel("G").getdata()), 200)
        spec = engine.make_spec("rect", 120, 150, 12)
        s = engine.clean_settings({"style": "line"})
        self.assertTrue((engine.line_mask(la, s, spec) == engine.line_mask(up, s, spec)).all())
        # and an old prepared image builds in line art too
        parts, _, stats = engine.build_parts(la, {"style": "line"}, spec, "T")
        self.assertEqual(sorted(parts), ["T_black.stl", "T_white.stl"])

    def test_the_honeycomb_style_is_unchanged_on_an_rgba_image(self):
        spec = engine.make_spec("rect", 120, 150, 12)
        la = Image.merge("LA", (self.img.getchannel("R"), self.img.getchannel("A")))
        s = engine.clean_settings({"detail": 3})
        self.assertEqual(engine.cell_stats(engine.make_cells(self.img, s, spec), spec),
                         engine.cell_stats(engine.make_cells(la, s, spec), spec))
        parts, _, stats = engine.build_parts(self.img, {}, spec, "T")
        self.assertEqual((list(parts), stats["style"]), (["T.stl"], "honeycomb"))
