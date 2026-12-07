"""The exact slice of a quote (docs/04 "Web lithophane order"; #164). The slicer is mocked except in the
real-slicer test, which runs only with SLICER_BIN set (slicer/README.md)."""
import datetime
import io
import os
import unittest
import zipfile
from decimal import Decimal
from pathlib import Path
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from apps.core import storage
from apps.core.models import Setting
from apps.production.profiles import lithophane_profiles
from apps.production.slicer import SliceFailed, SliceResult
from apps.sales import services as sales
from apps.store import services
from apps.store.models import LithophaneQuote
from apps.store.tests.test_quotes import QuoteFixture

FIXTURES = Path(__file__).resolve().parents[2] / "production" / "tests" / "fixtures" / "lithophane"
PHOTO = (FIXTURES / "rings.png").read_bytes()


def fake_3mf() -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("Metadata/slice_info.config", "<config/>")
    return out.getvalue()


FAKE_3MF = fake_3mf()  # built once: a zip carries its write time


class SliceQuoteTests(QuoteFixture):
    def setUp(self):
        super().setUp()
        res = self.create(params={"brightness": 0.1, "contrast": 1.3})
        self.quote = LithophaneQuote.objects.get(token=res.data["token"])
        storage.put_bytes(self.quote.photo_key, PHOTO, "image/png")
        with mock.patch("apps.store.tasks.slice_quote.delay"), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(f"/api/v1/store/lithophane/quotes/{self.quote.token}/submit/")
                             .status_code, 202)
        self.quote.refresh_from_db()

    def sliced(self, grams, minutes):
        return SliceResult(minutes=minutes, grams=grams, layers=1250, gcode_3mf=FAKE_3MF)

    def price_of(self, grams, minutes):
        return sales.quote_price(grams=grams, minutes=minutes, parts=self.size)["suggested_price"]

    def test_success_stores_the_files_and_the_exact_price(self):
        # the estimate's own figures: the final price matches, so it is accepted without asking
        with mock.patch("apps.production.slicer.slice_stl",
                        return_value=self.sliced(float(self.quote.est_grams), self.quote.est_minutes)) as slicer:
            self.assertEqual(services.run_quote_slice(self.quote.pk), "ready")
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, "ready")
        self.assertEqual((self.quote.final_grams, self.quote.final_minutes),
                         (self.quote.est_grams, self.quote.est_minutes))
        self.assertEqual(self.quote.final_price, self.price_of(self.quote.est_grams, self.quote.est_minutes))
        # the steps it was priced with are kept for the order page (#334)
        self.assertEqual(self.quote.price_steps["suggested_price"], str(self.quote.final_price))
        self.assertIn("filament", self.quote.price_steps)
        self.assertIsNotNone(self.quote.price_accepted_at)
        size = self.quote.size  # the thickness the model was built with, kept with the quote (#180)
        self.assertEqual(self.quote.params["thickness"], {"min_mm": str(size.min_thickness_mm),
                                                          "max_mm": str(size.max_thickness_mm),
                                                          "border_mm": str(size.border_mm)})
        self.assertAlmostEqual(self.quote.expires_at, timezone.now() + datetime.timedelta(days=7),
                               delta=datetime.timedelta(minutes=1))
        folder = f"store/quotes/{self.quote.token}/checked"
        self.assertEqual((self.quote.stl_key, self.quote.sliced_3mf_key),
                         (f"{folder}/model.stl", f"{folder}/sliced.gcode.3mf"))
        self.assertEqual(storage.read_bytes(self.quote.sliced_3mf_key), FAKE_3MF)
        # sliced with the current lithophane profile versions, and the quote records which (#237)
        used = lithophane_profiles()
        self.assertEqual(slicer.call_args.kwargs["profiles"], used)
        self.assertEqual(self.quote.slice_profiles, {kind: v.pk for kind, v in used.items()})
        self.assertGreater(storage.size(self.quote.stl_key), 84)  # a binary STL: header and triangle count, then triangles
        slicer.assert_called_once()

    def test_a_price_more_than_10_percent_off_waits_for_the_customer(self):
        with mock.patch("apps.production.slicer.slice_stl",
                        return_value=self.sliced(float(self.quote.est_grams) * 2, self.quote.est_minutes * 2)):
            services.run_quote_slice(self.quote.pk)
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, "ready")
        self.assertGreater(self.quote.final_price, self.quote.est_price * Decimal("1.1"))
        self.assertIsNone(self.quote.price_accepted_at)

    def test_brightness_and_contrast_reach_the_model(self):
        from apps.production import lithophane_geometry as geo

        seen = {}
        real = geo.heightmap

        def spy(data, params, mm_per_px):
            seen["params"] = params
            return real(data, params, mm_per_px)

        with mock.patch.object(geo, "heightmap", side_effect=spy), \
                mock.patch("apps.production.slicer.slice_stl", return_value=self.sliced(30.0, 200)):
            services.run_quote_slice(self.quote.pk)
        self.assertEqual((seen["params"].brightness, seen["params"].contrast, seen["params"].width_mm),
                         (0.1, 1.3, 100.0))

    def test_a_slicer_failure_fails_at_once_with_the_reason_and_alerts(self):
        boom = SliceFailed("The slicer took longer than 600 s.")
        with mock.patch("apps.production.slicer.slice_stl", side_effect=boom) as slicer, \
                self.assertLogs("apps.core.alerts", "ERROR") as alerts:
            self.assertEqual(services.run_quote_slice(self.quote.pk), "failed")
        self.assertEqual(slicer.call_count, 1)  # it would fail the same way again; the one worker stays free
        self.quote.refresh_from_db()
        self.assertEqual((self.quote.status, self.quote.failure_reason),
                         ("failed", "The slicer took longer than 600 s."))
        self.assertIn(str(self.quote.token), alerts.output[0])

    def test_a_passing_failure_is_retried_once(self):
        results = [OSError("storage hiccup"), self.sliced(30.0, 200)]
        with mock.patch("apps.production.slicer.slice_stl", side_effect=results):
            self.assertEqual(services.run_quote_slice(self.quote.pk), "ready")

    def test_only_a_slicing_quote_is_worked_on(self):
        with mock.patch("apps.production.slicer.slice_stl", return_value=self.sliced(30.0, 200)):
            services.run_quote_slice(self.quote.pk)
        with mock.patch("apps.production.slicer.slice_stl") as slicer:
            self.assertEqual(services.run_quote_slice(self.quote.pk), "skipped")
            self.assertEqual(services.run_quote_slice(999999), "skipped")
        slicer.assert_not_called()

    def test_a_photo_too_large_fails(self):
        storage.put_bytes(self.quote.photo_key, b"x" * (services.MAX_PHOTO_BYTES + 1), "image/png")
        with mock.patch("apps.production.slicer.slice_stl") as slicer, self.assertLogs("apps.core.alerts", "ERROR"):
            self.assertEqual(services.run_quote_slice(self.quote.pk), "failed")
        slicer.assert_not_called()

    def test_store_no_longer_configured_fails_before_slicing_and_leaves_no_files(self):
        Setting.objects.filter(key="store_pricing_printer").update(value="0")
        with mock.patch("apps.production.slicer.slice_stl") as slicer, \
                self.assertLogs("apps.core.alerts", "ERROR"):
            self.assertEqual(services.run_quote_slice(self.quote.pk), "failed")
        slicer.assert_not_called()
        self.quote.refresh_from_db()
        self.assertIn("printer", self.quote.failure_reason)
        self.assertFalse(storage.exists(f"store/quotes/{self.quote.token}/checked/model.stl"))

    def test_a_passing_failure_twice_fails(self):
        with mock.patch("apps.production.slicer.slice_stl", side_effect=OSError("down")) as slicer, \
                self.assertLogs("apps.core.alerts", "ERROR"):
            self.assertEqual(services.run_quote_slice(self.quote.pk), "failed")
        self.assertEqual(slicer.call_count, 2)

    def test_a_cheaper_final_price_is_accepted_without_asking(self):
        with mock.patch("apps.production.slicer.slice_stl",
                        return_value=self.sliced(float(self.quote.est_grams) / 3, self.quote.est_minutes // 3)):
            services.run_quote_slice(self.quote.pk)
        self.quote.refresh_from_db()
        self.assertLess(self.quote.final_price, self.quote.est_price * Decimal("0.9"))
        self.assertIsNotNone(self.quote.price_accepted_at)

    def test_no_files_are_left_when_the_quote_moved_on_meanwhile(self):
        def slice_then_expire(stl, profiles):
            LithophaneQuote.objects.filter(pk=self.quote.pk).update(status="expired")
            return self.sliced(30.0, 200)

        with mock.patch("apps.production.slicer.slice_stl", side_effect=slice_then_expire):
            self.assertEqual(services.run_quote_slice(self.quote.pk), "skipped")
        folder = f"store/quotes/{self.quote.token}/checked"
        self.assertFalse(storage.exists(f"{folder}/model.stl"))
        self.assertFalse(storage.exists(f"{folder}/sliced.gcode.3mf"))


class SubmitRunsTheChainTests(QuoteFixture):
    def test_submit_slices_when_tasks_run_inline(self):
        res = self.create()
        quote = LithophaneQuote.objects.get(token=res.data["token"])
        storage.put_bytes(quote.photo_key, PHOTO, "image/png")
        result = SliceResult(minutes=200, grams=30.0, layers=1250, gcode_3mf=FAKE_3MF)
        with mock.patch("apps.production.slicer.slice_stl", return_value=result), \
                self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/api/v1/store/lithophane/quotes/{quote.token}/submit/")
        quote.refresh_from_db()
        self.assertEqual(quote.status, "ready")

    def test_the_task_is_routed_to_the_slicer_queue(self):
        from django.conf import settings

        self.assertEqual(settings.CELERY_TASK_ROUTES["apps.store.tasks.slice_quote"], {"queue": "slicer"})


@unittest.skipUnless(os.environ.get("SLICER_BIN"), "set SLICER_BIN to slice for real (slicer/README.md)")
class RealSliceQuoteTests(QuoteFixture):
    def test_a_real_photo_becomes_a_ready_quote(self):
        res = self.create()
        quote = LithophaneQuote.objects.get(token=res.data["token"])
        storage.put_bytes(quote.photo_key, PHOTO, "image/png")
        with override_settings(SLICER_BIN=os.environ["SLICER_BIN"]), self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/api/v1/store/lithophane/quotes/{quote.token}/submit/")
        quote.refresh_from_db()
        self.assertEqual(quote.status, "ready", quote.failure_reason)
        self.assertGreater(quote.final_minutes, 30)
        self.assertGreater(quote.final_grams, 5)
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(storage.read_bytes(quote.sliced_3mf_key))))
