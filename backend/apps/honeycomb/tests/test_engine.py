"""The honeycomb engine (apps/honeycomb/engine.py; #242), ported from the old app's studio/tests.py EngineTests.
rembg is never called: the tests hand `prepare` a ready cut-out of a drawn head and shoulders."""
import io
import subprocess
import sys
import zipfile

from django.conf import settings
from django.test import SimpleTestCase
from PIL import Image, ImageDraw

from apps.honeycomb import engine


def synthetic_photo():
    """A simple drawn head-and-shoulders, no real person."""
    im = Image.new("RGB", (600, 750), (180, 200, 170))
    d = ImageDraw.Draw(im)
    d.ellipse((150, 520, 450, 900), fill=(40, 40, 60))
    d.ellipse((190, 140, 410, 440), fill=(200, 160, 130))
    d.ellipse((190, 110, 410, 260), fill=(30, 25, 20))
    for x in (250, 350):
        d.ellipse((x - 20, 280, x + 20, 300), fill=(20, 20, 20))
    d.arc((250, 330, 350, 400), 20, 160, fill=(60, 20, 20), width=8)
    return im


def synthetic_cutout(photo):
    m = Image.new("L", photo.size, 0)
    d = ImageDraw.Draw(m)
    d.ellipse((150, 520, 450, 900), fill=255)
    d.ellipse((190, 110, 410, 440), fill=255)
    out = photo.convert("RGBA")
    out.putalpha(m)
    return out


def prepared():
    photo = synthetic_photo()
    return engine.prepare(photo, cutout=synthetic_cutout(photo))


class EngineTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.la = prepared()

    def test_prepare_gives_grey_ink_and_a_subject_mask(self):
        self.assertEqual(self.la.mode, "RGBA")  # R tone, G line-art ink, A subject (#308)
        mask = self.la.getchannel("A")
        self.assertGreater(mask.getextrema()[1], 127)  # the person
        self.assertEqual(mask.getextrema()[0], 0)  # and background

    def test_every_shape_and_orientation_prints_as_closed_parts(self):
        cases = [("rect", 120, 150), ("rect", 228, 285), ("hexagon", 180, 208), ("circle", 200, 200),
                 ("circle", 170, 210)]
        for shape, w, h in cases:
            for orient in ("portrait", "landscape"):
                spec = engine.make_spec(shape, w, h, 12, orient, "T")
                label = f"{shape} {w}x{h} {orient}"
                with self.subTest(label):
                    data, preview, stats = engine.build_package(self.la, {"detail": 4}, spec, "T")
                    self.assertEqual(stats["loose_bits_removed"], 0)
                    # the all-black honeycomb is a desk piece (#326): no keyholes, a stand instead
                    self.assertEqual(stats["keyholes"], 0)
                    self.assertTrue(any(n.endswith("_stand.stl") for n in stats["parts"]))
                    for name, p in stats["parts"].items():
                        self.assertTrue(p["watertight"], name)
                        self.assertLessEqual(max(p["bbox_mm"][:2]), 256, f"{name} must fit the A1 bed")
                    stls = [n for n in zipfile.ZipFile(io.BytesIO(data)).namelist() if n.endswith(".stl")]
                    self.assertEqual(len(stls), (3 if spec["panels"] == 2 else 1) + 1)
                    readme = zipfile.ZipFile(io.BytesIO(data)).read("README.txt").decode()
                    self.assertIn("stand", readme)
                    self.assertNotIn("Hang on", readme)

    def test_a_piece_sold_as_wall_art_keeps_its_keyholes(self):
        # marked by migration 0012: built again, it stays the wall piece it was sold as (#326)
        spec = engine.make_spec("rect", 120, 150, 12, "portrait", "T")
        parts, _, stats = engine.build_parts(self.la, {"detail": 4, "mount": "wall"}, spec, "T")
        self.assertEqual((list(parts), stats["keyholes"], stats["stand_mm"]), (["T.stl"], 2, None))
        readme = engine._readme(spec, engine.clean_settings({}), stats)
        self.assertIn("Hang on two screws", readme)
        self.assertNotIn("stand", readme)

    def test_stand_slot_fits_every_frame_shape(self):
        for shape, w, h in (("rect", 180, 225), ("hexagon", 180, 208), ("circle", 200, 200), ("circle", 170, 210)):
            for orient in ("portrait", "landscape"):
                with self.subTest(f"{shape} {orient}"):
                    spec = engine.make_spec(shape, w, h, 12, orient)
                    m = engine._to_trimesh(engine.make_stand(spec))
                    L, D = engine.stand_size(spec)
                    self.assertTrue(m.is_watertight)
                    self.assertEqual(len(m.split(only_watertight=False)), 1)
                    # the slot really removed material, and the stand fits the bed
                    self.assertLess(m.volume, L * D * engine.STAND_H * 0.98)
                    self.assertLessEqual(max(m.extents[:2]), 254)

    def test_black_and_white_prints_as_two_closed_colours(self):
        for shape, w, h, orient in (("rect", 120, 150, "portrait"), ("hexagon", 180, 208, "landscape"),
                                    ("rect", 228, 285, "portrait")):
            spec = engine.make_spec(shape, w, h, 12, orient, "T")
            label = f"{shape} {orient}"
            with self.subTest(label):
                data, preview, stats = engine.build_package(self.la, {"style": "duo", "dark": 0.4}, spec, "T")
                self.assertEqual(stats["style"], "duo")
                self.assertEqual(stats["loose_bits_removed"], 0)
                self.assertEqual(stats["keyholes"], 2)  # it hangs on the wall
                self.assertIsNone(stats["stand_mm"])
                names = list(stats["parts"])
                self.assertTrue(any(n.endswith("_white.stl") for n in names), names)
                self.assertTrue(any(n.endswith("_black.stl") for n in names), names)
                self.assertFalse(any(n.endswith("_stand.stl") for n in names), names)
                for n, p in stats["parts"].items():
                    self.assertTrue(p["watertight"], n)
                    self.assertLessEqual(max(p["bbox_mm"][:2]), 256, n)
                    if n.endswith("_white.stl"):
                        self.assertLessEqual(p["bbox_mm"][2], engine.CAP_T + 0.01, n)  # white = front cap only
                self.assertIn("black & white", zipfile.ZipFile(io.BytesIO(data)).read("README.txt").decode())
        # more "dark areas" never means less black; black only ever falls on the person
        spec = engine.make_spec("rect", 120, 150, 12)
        b1, subj = engine.colour_map(self.la, engine.clean_settings({"style": "duo", "dark": 0.2}), spec)
        b2, _ = engine.colour_map(self.la, engine.clean_settings({"style": "duo", "dark": 0.6}), spec)
        self.assertGreater(b1.sum(), 0)
        self.assertLessEqual(b1.sum(), b2.sum())
        self.assertFalse((b2 & ~subj).any())

    def test_black_and_white_on_an_old_grey_upload(self):
        # a prepared image from before line art (LA, no ink) gets its ink added, as line art does
        spec = engine.make_spec("rect", 120, 150, 12, "portrait", "T")
        parts, _, stats = engine.build_parts(self.la.convert("LA"), {"style": "duo"}, spec, "T")
        self.assertTrue(any(n.endswith("_white.stl") for n in parts))

    def test_parts_and_package_agree(self):
        spec = engine.make_spec("rect", 228, 285, 12, "portrait", "T")  # two panels and the joiner
        parts, preview, stats = engine.build_parts(self.la, {"detail": 3}, spec, "HC-1")
        self.assertEqual(set(parts), {"HC-1_panel_top.stl", "HC-1_panel_bottom.stl", "HC-1_joiner_x2.stl",
                                      "HC-1_stand.stl"})
        self.assertEqual(set(parts), set(stats["parts"]))
        with zipfile.ZipFile(io.BytesIO(engine.package(parts, preview, stats, spec))) as z:
            self.assertEqual({n: z.read(n) for n in parts}, parts)
            self.assertIn("preview.png", z.namelist())
            self.assertIn("Two panels", z.read("README.txt").decode())
        self.assertTrue(all(len(stl) > 84 for stl in parts.values()))  # a binary STL: header, count, triangles

    def test_landscape_swaps_and_too_big_is_refused(self):
        sp = engine.make_spec("rect", 180, 225, 12, "landscape")
        self.assertEqual(sp["outer"], [249.0, 204.0])
        self.assertIsNone(engine.spec_problem(sp))
        self.assertIsNotNone(engine.spec_problem(engine.make_spec("rect", 260, 300, 12)))  # 284 mm short side
        self.assertIsNotNone(engine.spec_problem(engine.make_spec("rect", 200, 490, 12)))  # 514 mm long side

    def test_settings_are_clamped(self):
        s = engine.clean_settings({"frame": "x", "detail": 99, "zoom": "x", "brightness": float("nan"),
                                   "orient": "sideways"})
        self.assertIsNone(s["frame"])
        self.assertEqual(s["orient"], "portrait")
        self.assertEqual(s["detail"], 5)
        self.assertEqual(s["zoom"], engine.DEFAULTS["zoom"])
        self.assertEqual(s["brightness"], engine.DEFAULTS["brightness"])
        duo = engine.clean_settings({"style": "duo", "dark": 9})
        self.assertEqual((duo["style"], duo["dark"]), ("duo", 0.6))
        self.assertEqual(engine.clean_settings({})["dark"], 0.36)


class LightImportTests(SimpleTestCase):
    def test_sizes_and_settings_need_only_numpy_and_pil(self):
        # the API image has none of the heavy libraries: the engine must import and size frames without them
        code = (
            "import sys\n"
            "for m in ('cv2', 'rembg', 'onnxruntime', 'shapely', 'trimesh', 'manifold3d', 'django'):\n"
            "    sys.modules[m] = None\n"
            "from apps.honeycomb import engine\n"
            "spec = engine.make_spec('hexagon', 180, 208, 12, 'landscape')\n"
            "assert engine.spec_problem(spec) is None\n"
            "assert engine.clean_settings({'detail': 2})['detail'] == 2\n"
            "print('light')\n"
        )
        proc = subprocess.run([sys.executable, "-c", code], cwd=settings.BASE_DIR, capture_output=True, text=True,
                              timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("light", proc.stdout)
