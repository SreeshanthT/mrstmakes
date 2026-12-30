"""Staff test slice of a lithophane size (docs/06 "POST /lithophane-sizes/{id}/test-slice/"; #167)."""
from unittest import mock

from apps.core.tests.factories import default_photo_products, make_user
from apps.production.profiles import lithophane_profiles
from apps.production.slicer import SliceResult
from apps.store.models import LithophaneQuote
from apps.store.tests.test_quotes import QuoteFixture
from apps.store.tests.test_slice_quote import FAKE_3MF


class TestSliceTests(QuoteFixture):
    def setUp(self):
        super().setUp()
        default_photo_products()  # staff test a product while it is researched (#385)

    def url(self):
        return f"/api/v1/lithophane-sizes/{self.size.pk}/"

    def run_test_slice(self, grams=40.0, minutes=260):
        result = SliceResult(minutes=minutes, grams=grams, layers=1250, gcode_3mf=FAKE_3MF)
        with mock.patch("apps.production.slicer.slice_stl", return_value=result), \
                self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"{self.url()}test-slice/")

    def test_owner_test_slices_and_sees_the_result_with_the_steps(self):
        self.client.force_authenticate(make_user())
        res = self.run_test_slice()
        self.assertEqual(res.status_code, 202)
        quote = LithophaneQuote.objects.get(token=res.data["token"])
        self.assertEqual((quote.is_test, quote.status), (True, "ready"))
        self.assertEqual(quote.slice_profiles, {k: v.pk for k, v in lithophane_profiles().items()})  # #237
        last = self.client.get(self.url()).data["last_test"]
        self.assertEqual((last["status"], last["final_minutes"], last["final_grams"]), ("ready", 260, "40.00"))
        self.assertEqual(last["final_price"], str(quote.final_price))
        self.assertIn("token=", last["sliced_3mf_url"])
        self.assertEqual(last["price_steps"]["suggested_price"], str(quote.final_price))

    def test_an_inactive_size_can_be_tested_and_the_latest_test_wins(self):
        from apps.catalog import services as catalog

        catalog.update_size(actor=None, size_id=self.size.pk, active=False)
        self.client.force_authenticate(make_user())
        self.run_test_slice(minutes=100)
        res = self.run_test_slice(minutes=300)
        self.assertEqual(self.client.get(self.url()).data["last_test"]["token"], res.data["token"])

    def test_production_sees_the_result_without_steps_but_cannot_start_one(self):
        self.client.force_authenticate(make_user())
        self.run_test_slice()
        self.client.force_authenticate(make_user("maker", "Production"))
        self.assertEqual(self.client.post(f"{self.url()}test-slice/").status_code, 403)
        last = self.client.get(self.url()).data["last_test"]
        self.assertEqual(last["status"], "ready")
        self.assertNotIn("price_steps", last)

    def test_no_test_yet_and_a_failed_test_shows_its_reason(self):
        self.client.force_authenticate(make_user())
        self.assertIsNone(self.client.get(self.url()).data["last_test"])
        from apps.production.slicer import SliceFailed

        boom = SliceFailed("Slicer stopped with code 239")
        with self.assertLogs("apps.core.alerts", "ERROR"), \
                mock.patch("apps.production.slicer.slice_stl", side_effect=boom), \
                self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{self.url()}test-slice/")
        last = self.client.get(self.url()).data["last_test"]
        self.assertEqual((last["status"], last["failure_reason"]), ("failed", "Slicer stopped with code 239"))

    def test_customer_endpoints_never_serve_a_test_quote(self):
        self.client.force_authenticate(make_user())
        token = self.run_test_slice().data["token"]
        self.client.force_authenticate(None)
        base = f"/api/v1/store/lithophane/quotes/{token}/"
        self.assertEqual(self.client.get(base).status_code, 404)
        for action in ("accept/", "submit/", "upload-links/"):
            with self.subTest(action):
                self.assertEqual(self.client.post(f"{base}{action}").status_code, 404)

    def test_a_test_that_never_ran_ends_failed_not_slicing(self):
        import datetime

        from django.utils import timezone

        self.client.force_authenticate(make_user())
        with mock.patch("apps.store.tasks.slice_quote.delay"), self.captureOnCommitCallbacks(execute=True):
            token = self.client.post(f"{self.url()}test-slice/").data["token"]  # the worker never runs it
        LithophaneQuote.objects.filter(token=token).update(updated_at=timezone.now() - datetime.timedelta(hours=7))
        with self.assertLogs("apps.core.alerts", "ERROR"), self.captureOnCommitCallbacks(execute=True):
            last = self.client.get(self.url()).data["last_test"]
        self.assertEqual((last["status"], last["failure_reason"]), ("failed", "The slicer never started this quote."))

    def test_steps_are_hidden_once_settings_give_another_price(self):
        from apps.core.models import Setting

        self.client.force_authenticate(make_user())
        self.run_test_slice()
        self.assertIsNotNone(self.client.get(self.url()).data["last_test"]["price_steps"])
        Setting.objects.update_or_create(key="profit_pct", defaults={"value": "90"})
        last = self.client.get(self.url()).data["last_test"]
        self.assertIsNone(last["price_steps"])
        self.assertIsNotNone(last["final_price"])  # the stored price still shows
