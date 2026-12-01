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
from apps.core.tests.factories import make_printer
from apps.sales.models import Channel
from apps.store import services
from apps.store.models import LithophaneQuote

URL = "/api/v1/store/lithophane/quotes/"
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 200


class QuoteFixture(APITestCase):
    def setUp(self):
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
        Channel.objects.create(code="website", kind=Channel.Kind.STORE, commission_pct=Decimal("2"))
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
