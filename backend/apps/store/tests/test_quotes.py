"""Quote creation and photo upload (docs/06 "POST /store/lithophane/quotes/"; #163)."""
import datetime
import tempfile
from decimal import Decimal
from unittest import mock
from urllib.parse import urlsplit

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog import services as catalog
from apps.catalog.models import Product
from apps.core import storage
from apps.core.models import Setting
from apps.core.tests.factories import default_photo_products, make_printer, put_on_sale
from apps.sales.models import Channel
from apps.store import services
from apps.store.models import LithophaneQuote

URL = "/api/v1/store/lithophane/quotes/"
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 200


class QuoteFixture(APITestCase):
    def setUp(self):
        put_on_sale()
        cache.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="", TURNSTILE_ALLOW_FAKE=True,
                                     TURNSTILE_SECRET="")
        override.enable()
        self.addCleanup(override.disable)
        product = Product.objects.create(sku="LITHO-A5", name="Lithophane", category="lithophane",
                                         tracking_level="unit")
        printer = make_printer("A1-03", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                               resale_value=Decimal("6000"), life_hours=5000)
        Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE, "commission_pct": Decimal("2")})[0]
        Setting.objects.update_or_create(key="store_pricing_printer", defaults={"value": str(printer.pk)})
        self.size = catalog.create_size(actor=None, name="10 x 15 cm", width_mm=Decimal("100"),
                                        height_mm=Decimal("150"), product=product)
        floor = services.floor_stats(self.size)
        self.volume, self.detail = round(floor["volume_mm3"] * 1.6, 3), 8000

    def body(self, **over):
        return {"size": self.size.pk, "params": {"crop": [0, 0, 600, 900], "brightness": 0.1, "contrast": 1.2},
                "volume_mm3": str(self.volume), "detail_mm": str(self.detail), "photo_content_type": "image/jpeg",
                "preview_content_type": "image/png", "consent": True, "turnstile_token": "test-pass", **over}

    def create(self, **over):
        return self.client.post(URL, self.body(**over), format="json")

    def put(self, link, data, content_type):
        parts = urlsplit(link)
        return self.client.generic("PUT", f"{parts.path}?{parts.query}", data, content_type=content_type)


class CreateQuoteTests(QuoteFixture):
    def test_create_gives_a_token_upload_links_and_the_estimate(self):
        res = self.create()
        self.assertEqual(res.status_code, 201, res.data)
        quote = LithophaneQuote.objects.get(token=res.data["token"])
        self.assertEqual(quote.status, "awaiting_upload")
        self.assertEqual((quote.photo_key, quote.preview_key),
                         (f"store/quotes/{quote.token}/photo.jpg", f"store/quotes/{quote.token}/preview.png"))
        expected = services.checked_estimate(self.size, volume_mm3=Decimal(str(self.volume)),
                                             detail_mm=Decimal(self.detail))
        self.assertEqual((quote.est_grams, quote.est_minutes, quote.est_price),
                         (expected["grams"], expected["minutes"], expected["price"]))
        self.assertEqual(res.data["est_price"], str(expected["price"]))
        self.assertEqual(quote.params["contrast"], 1.2)
        self.assertIsNotNone(quote.consent_at)
        self.assertAlmostEqual(quote.expires_at, timezone.now() + datetime.timedelta(days=7),
                               delta=datetime.timedelta(minutes=1))
        # the links work: the browser PUTs straight to storage
        self.assertEqual(self.put(res.data["photo_upload_url"], PNG, "image/jpeg").status_code, 200)
        self.assertTrue(storage.exists(quote.photo_key))
        self.assertNotIn("id", res.data)  # the token is the only id

    def test_bad_input_is_refused_and_nothing_is_created(self):
        cases = [
            ({"photo_content_type": "image/heic"}, "validation_error"),
            ({"preview_content_type": "application/pdf"}, "validation_error"),
            ({"consent": False}, "validation_error"),
            ({"params": {"x": "y" * 3000}}, "validation_error"),
            ({"volume_mm3": "1"}, "bad_estimate"),
        ]
        for over, code in cases:
            with self.subTest(over):
                res = self.create(**over)
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, code))
        self.assertFalse(LithophaneQuote.objects.exists())

    @override_settings(TURNSTILE_ALLOW_FAKE=False)
    def test_turnstile_failure_creates_nothing(self):
        res = self.create()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "captcha_failed"))
        self.assertFalse(LithophaneQuote.objects.exists())

    def test_inactive_size_is_404(self):
        catalog.update_size(actor=None, size_id=self.size.pk, active=False)
        self.assertEqual(self.create().status_code, 404)


class SubmitQuoteTests(QuoteFixture):
    def setUp(self):
        super().setUp()
        res = self.create()
        self.token, self.photo_url = res.data["token"], res.data["photo_upload_url"]
        self.submit_url = f"{URL}{self.token}/submit/"

    def test_submit_moves_to_slicing_and_queues_the_slice_once(self):
        self.put(self.photo_url, PNG, "image/jpeg")
        with mock.patch("apps.store.tasks.slice_quote.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(self.submit_url)
        self.assertEqual((res.status_code, res.data["status"]), (202, "slicing"))
        quote = LithophaneQuote.objects.get(token=self.token)
        delay.assert_called_once_with(quote.pk)
        with mock.patch("apps.store.tasks.slice_quote.delay") as delay:
            res = self.client.post(self.submit_url)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
        delay.assert_not_called()

    def test_a_quote_left_open_is_not_sliced_once_the_lithophane_is_researching(self):
        self.put(self.photo_url, PNG, "image/jpeg")
        default_photo_products()
        with mock.patch("apps.store.tasks.slice_quote.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(self.submit_url)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "not_on_sale"))
        delay.assert_not_called()
        self.assertEqual(LithophaneQuote.objects.get(token=self.token).status, "awaiting_upload")

    def test_photo_missing(self):
        res = self.client.post(self.submit_url)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "photo_missing"))
        self.assertEqual(LithophaneQuote.objects.get(token=self.token).status, "awaiting_upload")

    def test_too_large_or_empty_photo(self):
        quote = LithophaneQuote.objects.get(token=self.token)
        for data, code in ((b"", "file_empty"), (b"x" * (services.MAX_PHOTO_BYTES + 1), "file_too_large")):
            with self.subTest(code):
                storage.put_bytes(quote.photo_key, data, "image/jpeg")
                res = self.client.post(self.submit_url)
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, code))

    def test_expired_quote(self):
        self.put(self.photo_url, PNG, "image/jpeg")
        LithophaneQuote.objects.filter(token=self.token).update(expires_at=timezone.now())
        res = self.client.post(self.submit_url)
        self.assertEqual((res.status_code, res.data["error"]["fields"]), (409, {"status": "expired"}))

    def test_unknown_token(self):
        self.assertEqual(self.client.post(f"{URL}00000000-0000-4000-8000-000000000000/submit/").status_code, 404)
        self.assertEqual(self.client.post(f"{URL}not-a-token/submit/").status_code, 404)


class StorageSizeTests(QuoteFixture):
    def test_size_on_local_storage(self):
        storage.put_bytes("store/x/a.bin", b"12345")
        self.assertEqual(storage.size("store/x/a.bin"), 5)
        with self.assertRaises(Exception) as ctx:
            storage.size("store/x/missing.bin")
        self.assertEqual(ctx.exception.code, "file_not_found")

    def test_size_on_s3(self):
        from apps.core.storage import S3Storage

        client = mock.Mock()
        client.head_object.return_value = {"ContentLength": 1234}
        self.assertEqual(S3Storage(bucket="b", client=client).size("store/x/a.bin"), 1234)


class QuoteSelfReviewTests(QuoteFixture):
    def setUp(self):
        super().setUp()
        res = self.create()
        self.token, self.photo_url, self.preview_url = (res.data["token"], res.data["photo_upload_url"],
                                                        res.data["preview_upload_url"])
        self.submit_url = f"{URL}{self.token}/submit/"

    def submit(self):
        with mock.patch("apps.store.tasks.slice_quote.delay"), self.captureOnCommitCallbacks(execute=True):
            return self.client.post(self.submit_url)

    def test_submit_seals_the_checked_files_so_a_late_upload_changes_nothing(self):
        self.put(self.photo_url, PNG, "image/jpeg")
        self.put(self.preview_url, PNG, "image/png")
        self.assertEqual(self.submit().status_code, 202)
        quote = LithophaneQuote.objects.get(token=self.token)
        self.assertEqual((quote.photo_key, quote.preview_key),
                         (f"store/quotes/{quote.token}/checked/photo.jpg",
                          f"store/quotes/{quote.token}/checked/preview.png"))
        self.assertEqual(storage.read_bytes(quote.photo_key), PNG)
        self.assertFalse(storage.exists(f"store/quotes/{quote.token}/photo.jpg"))
        self.put(self.photo_url, b"swapped" * 1000, "image/jpeg")  # the old link still works for a while
        self.assertEqual(storage.read_bytes(quote.photo_key), PNG)

    def test_no_preview_is_fine(self):
        self.put(self.photo_url, PNG, "image/jpeg")
        self.assertEqual(self.submit().status_code, 202)
        self.assertEqual(LithophaneQuote.objects.get(token=self.token).preview_key, "")

    def test_preview_limits(self):
        self.put(self.photo_url, PNG, "image/jpeg")
        quote = LithophaneQuote.objects.get(token=self.token)
        for data, code in ((b"", "file_empty"), (b"x" * (services.MAX_PREVIEW_BYTES + 1), "file_too_large")):
            with self.subTest(code):
                storage.put_bytes(quote.preview_key, data, "image/png")
                res = self.submit()
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, code))
                self.assertIn("preview", res.data["error"]["fields"])

    def test_other_states_are_named(self):
        LithophaneQuote.objects.filter(token=self.token).update(status="failed", failure_reason="x")
        res = self.submit()
        self.assertEqual((res.status_code, res.data["error"]["fields"]), (409, {"status": "failed"}))

    def test_fresh_upload_links_while_waiting(self):
        res = self.client.post(f"{URL}{self.token}/upload-links/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(self.put(res.data["photo_upload_url"], PNG, "image/jpeg").status_code, 200)
        self.assertEqual(self.submit().status_code, 202)
        res = self.client.post(f"{URL}{self.token}/upload-links/")
        self.assertEqual((res.status_code, res.data["error"]["fields"]), (409, {"status": "slicing"}))

    def test_bad_detail_and_bad_params(self):
        res = self.create(detail_mm="99999999")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "bad_estimate"))
        for params in ({"crop": "abc"}, {"crop": [0, 0, 0, 10]}, {"brightness": 5}, {"contrast": "x"},
                       {"foo": 1}, [1, 2], {"brightness": True}):
            with self.subTest(params):
                res = self.create(params=params)
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
                self.assertIn("params", res.data["error"]["fields"])

    def test_floor_figures_are_stored_when_the_floor_price_wins(self):
        floor = services.floor_stats(self.size)
        res = self.create(volume_mm3=str(round(floor["volume_mm3"], 3)), detail_mm="0")
        quote = LithophaneQuote.objects.get(token=res.data["token"])
        from apps.production.services import estimate_lithophane

        e = estimate_lithophane(volume_mm3=floor["volume_mm3"], height_mm=150, detail_mm=floor["detail_mm"])
        self.assertEqual((quote.est_grams, quote.est_minutes), (e["grams"], e["minutes"]))

    def test_submit_has_its_own_throttle(self):
        from rest_framework.throttling import ScopedRateThrottle

        rates = {"store_quote": "1/min", "store_quote_submit": "100/min"}
        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", rates):
            cache.clear()
            self.assertEqual(self.create().status_code, 201)
            self.assertEqual(self.create().status_code, 429)
            self.assertEqual(self.client.post(self.submit_url).status_code, 409)  # photo missing, not throttled
