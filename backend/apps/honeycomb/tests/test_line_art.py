"""Line art: a black drawing and frame over a white honeycomb mesh, printed in two colours (#308), ported from the
honeycomb app's tests (commit 4136eff). rembg is never called: `prepare` gets a ready cut-out."""
import io
import zipfile

import numpy as np
from django.test import SimpleTestCase
from PIL import Image

from apps.honeycomb import engine
from apps.honeycomb.tests.test_engine import synthetic_cutout, synthetic_photo


class LineSettingsTests(SimpleTestCase):
    """Settings only: numpy and PIL, so these run everywhere."""

    def test_style_and_line_settings_are_clamped(self):
        self.assertEqual(engine.clean_settings({})["style"], "honeycomb")
        s = engine.clean_settings({"style": "line", "lines": 5, "weight": -1, "mesh": 99})
        self.assertEqual((s["style"], s["lines"], s["weight"], s["mesh"]), ("line", 1.0, 0.0, 6.0))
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


class NotPricedYetTests(SimpleTestCase):
    def test_quotes_and_designs_stay_single_colour_until_the_price_knows_two(self):
        from apps.honeycomb import services

        self.assertEqual(services._priced_styles(engine.clean_settings({"style": "line"}))["style"], "honeycomb")
        self.assertEqual(services._clean_design_settings({"style": "line", "mesh": 5})["style"], "honeycomb")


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
