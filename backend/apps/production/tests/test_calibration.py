"""Re-fitting the instant estimate to the current print profiles (production/calibration.py; #241)."""
import json
import math
from decimal import Decimal
from io import StringIO
from unittest import mock

from django.core.management import CommandError, call_command
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.models import AuditLog, Setting
from apps.core.services import get_setting
from apps.core.tests.factories import make_user
from apps.production import calibration, lithophane_geometry as geo, profiles
from apps.production.models import SlicerProfile
from apps.production.slicer import SliceFailed, SliceResult

TRUE = {"flow": 0.95, "a": 5.0, "b": 2.0, "c": 0.05, "d": 0.02}
DENSITY = 1.26  # filament_pla.json


def truth(scale=1.0):
    """What the fake slicer answers for each panel of the set, in slicing order: grams and minutes from a known
    formula, so the fit must find it again."""
    answers = []
    for image, sizes in calibration.LITHOPHANE_SET:
        data = (calibration.SET_DIR / image).read_bytes()
        for width, height in sizes:
            params = geo.LithophaneParams(width_mm=width, height_mm=height)
            stats = geo.stats(geo.heightmap(data, params, geo.DEFAULT_MM_PER_PX), params)
            grams = stats["volume_mm3"] / 1000 * DENSITY * TRUE["flow"]
            layers = math.ceil(height / 0.12)
            minutes = TRUE["a"] + TRUE["b"] * grams + TRUE["c"] * layers + TRUE["d"] * stats["detail_mm"]
            answers.append(SliceResult(minutes=round(minutes * scale), grams=round(grams, 2), layers=layers,
                                       gcode_3mf=b"3mf"))
    return answers


class CalibrateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.answers = truth()

    def setUp(self):
        self.owner = make_user()

    def run_calibration(self, answers=None, **kwargs):
        with mock.patch("apps.production.slicer.slice_stl", side_effect=answers or list(self.answers)) as slicer:
            report = calibration.calibrate("lithophane", actor=self.owner, log=lambda *_: None, **kwargs)
        return report, slicer

    def test_the_fit_finds_the_formula_and_saves_it_with_the_versions(self):
        report, slicer = self.run_calibration()
        self.assertTrue(report["saved"])
        self.assertEqual(slicer.call_args.kwargs["profiles"], profiles.lithophane_profiles())
        self.assertAlmostEqual(float(get_setting("lithophane_flow_factor")), TRUE["flow"], places=2)
        for key, places in (("a", 0), ("b", 1), ("c", 2), ("d", 2)):  # each coefficient lands on its own column
            self.assertAlmostEqual(float(get_setting(f"lithophane_minutes_{key}")), TRUE[key], places=places, msg=key)
        self.assertEqual(Decimal(get_setting("lithophane_density")), Decimal("1.26"))
        self.assertEqual(Decimal(get_setting("lithophane_layer_mm")), Decimal("0.12"))  # same as default: not stored
        self.assertLess(report["minutes_error_pct"]["max"], 2)
        self.assertTrue(AuditLog.objects.filter(table_name="core_setting", row_id="lithophane_minutes_a").exists())
        record = json.loads(Setting.objects.get(key=calibration.RECORD_KEY).value)
        self.assertEqual(record["profiles"], profiles.version_ids(profiles.lithophane_profiles()))
        self.assertEqual(record["slices"], len(self.answers))
        self.assertFalse(calibration.calibration_status()["stale"])

    def test_a_dry_run_saves_nothing(self):
        before = dict(Setting.objects.values_list("key", "value"))
        report, _ = self.run_calibration(dry_run=True)
        self.assertFalse(report["saved"])
        self.assertIn("lithophane_minutes_a", report["settings"])
        self.assertEqual(dict(Setting.objects.values_list("key", "value")), before)

    def test_too_few_slices_save_nothing_and_say_why(self):
        answers = [SliceFailed("boom")] * (len(self.answers) - 3) + list(self.answers[:3])
        before = dict(Setting.objects.values_list("key", "value"))
        with self.assertRaises(Exception) as ctx:
            self.run_calibration(answers=answers)
        self.assertEqual(ctx.exception.code, "calibration_failed")
        self.assertIn("boom", ctx.exception.message)
        self.assertEqual(dict(Setting.objects.values_list("key", "value")), before)

    def test_a_fit_out_of_range_saves_nothing(self):
        before = dict(Setting.objects.values_list("key", "value"))
        with self.assertRaises(Exception) as ctx:
            self.run_calibration(answers=truth(scale=1000))  # minutes a thousand times too long
        self.assertEqual(ctx.exception.code, "calibration_failed")
        self.assertIn("out of range", ctx.exception.message)
        self.assertEqual(dict(Setting.objects.values_list("key", "value")), before)

    def test_a_profile_without_a_usable_layer_height_is_a_clear_error(self):
        litho = SlicerProfile.objects.get(name="Lithophane 0.12 mm")
        profiles.new_version(actor=None, profile=litho, overrides={"layer_height": "0"})
        with self.assertRaises(Exception) as ctx:
            self.run_calibration()
        self.assertEqual(ctx.exception.code, "calibration_failed")
        self.assertIn("layer_height", ctx.exception.message)

    def test_honeycomb_has_nothing_to_calibrate_yet(self):
        with self.assertRaises(Exception) as ctx:
            calibration.calibrate("honeycomb")
        self.assertEqual(ctx.exception.code, "not_available")
        with self.assertRaises(CommandError):
            call_command("calibrate_estimate", "honeycomb", stdout=StringIO())

    def test_the_command_prints_the_fit(self):
        out = StringIO()
        with mock.patch("apps.production.slicer.slice_stl", side_effect=list(self.answers)):
            call_command("calibrate_estimate", "lithophane", "--dry-run", stdout=out)
        self.assertIn("lithophane_minutes_b", out.getvalue())
        self.assertIn("Dry run: nothing saved.", out.getvalue())


class StatusTests(TestCase):
    def test_the_baseline_is_version_1_even_if_a_profile_was_edited_before_the_migration(self):
        record = json.loads(Setting.objects.get(key=calibration.RECORD_KEY).value)
        litho = SlicerProfile.objects.get(name="Lithophane 0.12 mm")
        self.assertEqual(record["profiles"]["process"], litho.versions.get(number=1).pk)
        self.assertIsNone(record["at"])

    def test_a_fresh_install_is_calibrated_and_a_profile_change_makes_it_stale(self):
        self.assertFalse(calibration.calibration_status()["stale"])  # the seeded versions are the baseline
        litho = SlicerProfile.objects.get(name="Lithophane 0.12 mm")
        profiles.new_version(actor=None, profile=litho, overrides={"wall_loops": "3"})
        self.assertTrue(calibration.calibration_status()["stale"])

    def test_choosing_another_default_makes_it_stale(self):
        fine = profiles.create_profile(actor=None, name="Fine", kind="process", base_preset="process_lithophane.json",
                                       overrides={})
        profiles.set_defaults(actor=None, changes={"lithophane_process_profile": fine.pk})
        self.assertTrue(calibration.calibration_status()["stale"])

    def test_without_a_record_it_is_stale(self):
        Setting.objects.filter(key=calibration.RECORD_KEY).delete()
        status = calibration.calibration_status()
        self.assertEqual((status["stale"], status["calibrated_at"]), (True, None))

    def test_honeycomb_is_never_flagged(self):
        self.assertFalse(calibration.calibration_status("honeycomb")["stale"])


class CalibrationApiTests(APITestCase):
    def test_the_owner_sees_the_status_and_production_does_not(self):
        self.client.force_authenticate(make_user())
        res = self.client.get("/api/v1/settings/calibration/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["lithophane"]["stale"], False)
        self.client.force_authenticate(make_user("pm", "Production Manager"))
        self.assertEqual(self.client.get("/api/v1/settings/calibration/").status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get("/api/v1/settings/calibration/").status_code, 401)

