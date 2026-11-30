"""Lithophane geometry: heightmap, stats and STL (docs/05 "Lithophane geometry"; #153)."""
import io
import json
from pathlib import Path
from unittest import mock

import numpy as np
from django.test import SimpleTestCase
from PIL import Image
from stl import mesh as stlmesh

from apps.production import lithophane_geometry as geo
from apps.production.lithophane_geometry import GeometryError, LithophaneParams

FIXTURES = Path(__file__).parent / "fixtures" / "lithophane"


def png(array, mode="L", exif=None) -> bytes:
    out = io.BytesIO()
    img = Image.fromarray(np.asarray(array, dtype=np.uint8))  # uint8: 2-D is L, 3 channels RGB, 4 RGBA
    assert img.mode == mode, img.mode
    if exif is not None:
        img.save(out, "JPEG", exif=exif)
    else:
        img.save(out, "PNG")
    return out.getvalue()


def solid(value, shape=(150, 100)) -> bytes:
    return png(np.full(shape, value))


def load_stl(data: bytes) -> stlmesh.Mesh:
    return stlmesh.Mesh.from_file("lithophane.stl", fh=io.BytesIO(data))


class HeightmapTests(SimpleTestCase):
    def test_white_is_min_and_black_is_max_with_analytic_volumes(self):
        p = LithophaneParams(width_mm=100, height_mm=150, border_mm=0)
        white = geo.heightmap(solid(255), p)
        black = geo.heightmap(solid(0), p)
        self.assertTrue(np.allclose(white, 0.8))
        self.assertTrue(np.allclose(black, 3.0))
        self.assertAlmostEqual(geo.stats(white, p)["volume_mm3"], 100 * 150 * 0.8, delta=12000 * 0.001)
        self.assertAlmostEqual(geo.stats(black, p)["volume_mm3"], 100 * 150 * 3.0, delta=45000 * 0.001)

    def test_grid_matches_the_pixel_size_and_the_footprint_is_the_size(self):
        p = LithophaneParams(width_mm=100, height_mm=150)
        hm = geo.heightmap(solid(128), p, mm_per_px=0.4)
        self.assertEqual(hm.shape, (376, 251))  # 375 x 250 cells of 0.4 mm
        self.assertEqual(geo.stats(hm, p)["footprint"], [100, 150])

    def test_border_is_full_thickness_and_inside_is_not(self):
        p = LithophaneParams(width_mm=100, height_mm=150, border_mm=3)
        hm = geo.heightmap(solid(255), p, mm_per_px=0.5)
        b = 6  # 3 mm at 0.5 mm per cell: vertices 0..6 from each edge are border
        for edge in (hm[:, :b + 1], hm[:, -(b + 1):], hm[:b + 1, :], hm[-(b + 1):, :]):
            self.assertTrue(np.allclose(edge, 3.0))
        self.assertTrue(np.allclose(hm[b + 1:-(b + 1), b + 1:-(b + 1)], 0.8))
        self.assertEqual(geo.stats(hm, p)["max_thickness"], 3.0)

    def test_brightness_and_contrast_follow_the_spec(self):
        grey = solid(round(0.4 * 255), (50, 50))  # luma 0.4

        def thickness(**kw):
            p = LithophaneParams(width_mm=50, height_mm=50, border_mm=0, **kw)
            return float(geo.heightmap(grey, p, mm_per_px=5)[2, 2])

        luma = round(0.4 * 255) / 255
        expect = lambda l: 0.8 + (1 - l) * 2.2  # noqa: E731
        self.assertAlmostEqual(thickness(), expect(luma), places=6)
        self.assertAlmostEqual(thickness(brightness=0.2), expect(luma + 0.2), places=6)
        self.assertAlmostEqual(thickness(contrast=2), expect((luma - 0.5) * 2 + 0.5), places=6)
        self.assertAlmostEqual(thickness(brightness=1), 0.8, places=6)  # clamped to white

    def test_photo_is_centre_cropped_to_the_size_aspect(self):
        # a wide photo: black left third, white middle, black right third; a square panel keeps the middle
        a = np.zeros((90, 270))
        a[:, 90:180] = 255
        p = LithophaneParams(width_mm=40, height_mm=40, border_mm=0)
        hm = geo.heightmap(png(a), p, mm_per_px=1)
        self.assertTrue(np.allclose(hm[5:-5, 5:-5], 0.8, atol=0.05))

    def test_exif_orientation_is_applied(self):
        # stored landscape, black top half; EXIF says rotate 90 so it is portrait, black on one side
        a = np.full((60, 120, 3), 255)
        a[:30] = 0
        exif = Image.Exif()
        exif[0x0112] = 6  # rotate 90 CW on display
        p = LithophaneParams(width_mm=60, height_mm=120, border_mm=0)
        hm = geo.heightmap(png(a, "RGB", exif=exif), p, mm_per_px=2)
        left, right = hm[10:-10, 2:10].mean(), hm[10:-10, -10:-2].mean()
        self.assertGreater(abs(left - right), 1.5)  # one side dark, one light: the photo was turned upright

    def test_bad_input_is_refused(self):
        p = LithophaneParams(width_mm=100, height_mm=150)
        with self.assertRaises(GeometryError):
            geo.heightmap(b"not an image", p)
        with self.assertRaises(GeometryError):
            geo.heightmap(solid(0), LithophaneParams(width_mm=10, height_mm=10, border_mm=5))
        with self.assertRaises(GeometryError):
            geo.heightmap(solid(0), LithophaneParams(width_mm=100, height_mm=150, min_mm=3, max_mm=1))
        with self.assertRaises(GeometryError):
            geo.heightmap(solid(0), p, mm_per_px=0)
        with mock.patch.object(geo, "MAX_PIXELS", 100), self.assertRaises(GeometryError):
            geo.heightmap(solid(0), p)


class StlTests(SimpleTestCase):
    def setUp(self):
        self.p = LithophaneParams(width_mm=60, height_mm=90)
        noise = np.random.default_rng(3).integers(0, 256, (90, 60))
        self.hm = geo.heightmap(png(noise), self.p, mm_per_px=0.5)

    def test_stl_is_watertight_and_holds_the_stats_volume(self):
        m = load_stl(geo.to_stl(self.hm, self.p))
        self.assertTrue(m.is_closed(exact=True))
        volume, _, _ = m.get_mass_properties()
        expected = geo.stats(self.hm, self.p)["volume_mm3"]
        self.assertAlmostEqual(volume, expected, delta=expected * 0.01)
        self.assertTrue(np.allclose(m.min_, [0, 0, 0]))
        self.assertTrue(np.allclose(m.max_, [60, 90, 3.0]))

    def test_standing_stl_has_the_picture_height_along_z(self):
        m = load_stl(geo.to_stl(self.hm, self.p, standing=True))
        self.assertTrue(m.is_closed(exact=True))
        self.assertTrue(np.allclose(m.max_ - m.min_, [60, 3.0, 90]))
        self.assertAlmostEqual(m.min_[2], 0)
        volume, _, _ = m.get_mass_properties()
        self.assertAlmostEqual(volume, geo.stats(self.hm, self.p)["volume_mm3"], delta=1)


class ParityFixtureTests(SimpleTestCase):
    """The browser preview checks itself against the same files (store parity test)."""

    def test_fixtures_match_expected_json(self):
        spec = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
        self.assertEqual(len(spec["cases"]), 4)
        for case in spec["cases"]:
            with self.subTest(case["image"]):
                p = LithophaneParams(**case["params"])
                s = geo.stats(geo.heightmap((FIXTURES / case["image"]).read_bytes(), p, case["mm_per_px"]), p)
                want = case["expected"]
                self.assertAlmostEqual(s["volume_mm3"], want["volume_mm3"], delta=want["volume_mm3"] * 0.01)
                self.assertEqual(s["max_thickness"], want["max_thickness"])
                self.assertAlmostEqual(s["detail_mm"], want["detail_mm"], delta=want["detail_mm"] * 0.01)


class SelfReviewEdgeCaseTests(SimpleTestCase):
    def test_sixteen_bit_photos_are_scaled_not_clipped(self):
        ramp = np.tile(np.linspace(0, 65535, 100), (100, 1)).astype(np.uint16)
        out = io.BytesIO()
        Image.fromarray(ramp).save(out, "PNG")  # uint16 -> mode I;16 (passing the mode is rejected by some Pillow versions)
        p = LithophaneParams(width_mm=50, height_mm=50, border_mm=0)
        hm = geo.heightmap(out.getvalue(), p, mm_per_px=1)
        self.assertAlmostEqual(float(hm[25, 0]), 3.0, delta=0.05)  # black end
        self.assertAlmostEqual(float(hm[25, -1]), 0.8, delta=0.05)  # white end
        self.assertAlmostEqual(float(hm.mean()), 1.9, delta=0.1)

    def test_transparent_areas_count_as_white(self):
        rgba = np.zeros((60, 60, 4), dtype=np.uint8)  # black, fully transparent
        p = LithophaneParams(width_mm=30, height_mm=30, border_mm=0)
        hm = geo.heightmap(png(rgba, "RGBA"), p, mm_per_px=1)
        self.assertTrue(np.allclose(hm, 0.8))

    def test_rounding_is_half_up_like_javascript(self):
        self.assertEqual(geo.round_half_up(252.5), 253)
        self.assertEqual(geo.round_half_up(12.5), 13)
        self.assertEqual(geo.round_half_up(2.4999), 2)
        p = LithophaneParams(width_mm=101, height_mm=150, border_mm=5)
        self.assertEqual(geo.grid_size(p, 0.4), (253, 375))  # Python's round() would give 252
        hm = geo.heightmap(solid(255), p, mm_per_px=0.4)
        bx = 13  # 5 mm / (101 / 253) = 12.52 -> 13
        self.assertTrue(np.allclose(hm[200, :bx + 1], 3.0))
        self.assertAlmostEqual(float(hm[200, bx + 1]), 0.8)

    def test_sizes_and_numbers_are_bounded(self):
        for bad in (dict(width_mm=float("inf"), height_mm=100), dict(width_mm=float("nan"), height_mm=100),
                    dict(width_mm=300, height_mm=100), dict(width_mm=100, height_mm=100, contrast=float("inf"))):
            with self.subTest(bad), self.assertRaises(GeometryError):
                geo.heightmap(solid(0), LithophaneParams(**bad))
        with self.assertRaises(GeometryError):
            geo.heightmap(solid(0), LithophaneParams(width_mm=200, height_mm=200), mm_per_px=0.05)
        with self.assertRaises(GeometryError):
            geo.heightmap(solid(0), LithophaneParams(width_mm=100, height_mm=100), mm_per_px=float("nan"))

    def test_corrupt_files_raise_geometry_error(self):
        good = png(np.full((40, 40), 100))
        for data in (good[:60], good[:8] + b"\x00" * 200, b""):
            with self.subTest(len(data)), self.assertRaises(GeometryError):
                geo.heightmap(data, LithophaneParams(width_mm=20, height_mm=20, border_mm=0))

    def test_orientation_top_row_up_and_relief_facing_minus_y(self):
        a = np.full((40, 30), 255)
        a[:4] = 0  # dark band along the top of the picture, dark band down the left
        a[:, :3] = 0
        p = LithophaneParams(width_mm=30, height_mm=40, border_mm=0)
        hm = geo.heightmap(png(a), p, mm_per_px=1)
        flat = load_stl(geo.to_stl(hm, p))
        thick = flat.vectors.reshape(-1, 3)
        thick = thick[thick[:, 2] > 2.9]  # vertices of the dark (thick) bands
        # flat, seen from above (the relief side): the top of the picture is at +Y, its left at small X
        self.assertGreater(thick[:, 1].max(), 39)
        self.assertLess(thick[:, 0].min(), 1)
        self.assertTrue(((thick[:, 1] > 35) | (thick[:, 0] < 4)).all())
        standing = load_stl(geo.to_stl(hm, p, standing=True)).vectors.reshape(-1, 3)
        relief = standing[standing[:, 1] < -2.9]  # the thick bands stick out towards -Y
        self.assertGreater(len(relief), 0)
        self.assertTrue(((relief[:, 2] > 35) | (relief[:, 0] < 4)).all())  # top of the picture is up
        self.assertGreater(relief[:, 2].max(), 39)
        self.assertTrue((standing[:, 1] <= 1e-6).all())  # the flat back is at y = 0, relief in front
