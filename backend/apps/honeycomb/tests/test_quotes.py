"""Honeycomb quotes: upload, preparation, poll and purge (docs/06 "/store/honeycomb/"; #245). rembg is never called:
`engine.prepare` is patched to use the synthetic cut-out."""
import datetime
import io
import logging
import tempfile
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APITestCase

from apps.core import storage
from apps.honeycomb import engine, services
from apps.honeycomb.models import FrameSize, HoneycombQuote
from apps.honeycomb.tests.test_engine import synthetic_cutout, synthetic_photo

BASE = "/api/v1/store/honeycomb/"
REAL_PREPARE = engine.prepare


def fake_prepare(photo, **kwargs):
    photo = photo.convert("RGB").resize((600, 750))
    return REAL_PREPARE(photo, cutout=synthetic_cutout(photo))


def jpeg() -> bytes:
    buf = io.BytesIO()
    synthetic_photo().save(buf, "JPEG")
    return buf.getvalue()


class QuoteFixture(APITestCase):
    def setUp(self):
        # the desk-stand frames need their stand to be offered (#327): 0 g and 0 min keep the prices tested here
        FrameSize.objects.filter(style="honeycomb").update(stand_grams=0, stand_minutes=0)
        cache.clear()  # throttle counters
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="", TURNSTILE_ALLOW_FAKE=True,
                                     TURNSTILE_SECRET="")
        override.enable()
        self.addCleanup(override.disable)
        patcher = mock.patch.object(engine, "prepare", side_effect=fake_prepare)
        self.prepare = patcher.start()
        self.addCleanup(patcher.stop)

    def create(self, **over):
        body = {"photo_content_type": "image/jpeg", "consent": True, "turnstile_token": "test-pass", **over}
        return self.client.post(f"{BASE}quotes/", body, format="json")

    def uploaded(self, data=None):
        res = self.create()
        self.assertEqual(res.status_code, 201, res.data)
        quote = HoneycombQuote.objects.get(token=res.data["token"])
        storage.put_bytes(quote.photo_key, jpeg() if data is None else data, "image/jpeg")
        return quote

    def submit(self, quote):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"{BASE}quotes/{quote.token}/submit/")

    def poll(self, quote):
        return self.client.get(f"{BASE}quotes/{quote.token}/")


class OptionsTests(QuoteFixture):
    def test_active_frames_with_drawings_and_the_engine_numbers(self):
        FrameSize.objects.filter(name="Small").update(active=False)
        data = self.client.get(f"{BASE}options/").data
        names = [(f["name"], f["shape"]) for f in data["frames"]]
        self.assertNotIn(("Small", "rect"), names)
        self.assertEqual(names[0], ("Medium", "rect"))
        self.assertEqual(data["frames"][0]["orientations"][0]["orient"], "portrait")
        self.assertEqual(data["engine"]["detail_cell"]["4"], engine.DETAIL_CELL[4])
        self.assertEqual(data["engine"]["limits"]["zoom"], list(engine.LIMITS["zoom"]))
        self.assertEqual((data["engine"]["min_wall"], data["engine"]["gamma"]), (engine.MIN_WALL, engine.GAMMA))
        self.assertEqual(data["currency"], "INR")


class LifecycleTests(QuoteFixture):
    def test_upload_submit_prepare_and_poll(self):
        quote = self.uploaded()
        self.assertEqual(self.poll(quote).data["prepared_url"], None)
        res = self.submit(quote)
        self.assertEqual((res.status_code, res.data["status"]), (202, "preparing"))  # answered before the task
        quote.refresh_from_db()
        self.assertEqual(quote.status, "ready")
        self.assertTrue(quote.photo_key.startswith(f"store/honeycomb/{quote.token}/checked/"))
        self.assertFalse(storage.exists(f"store/honeycomb/{quote.token}/photo.jpg"))  # sealed and moved
        prepared = Image.open(io.BytesIO(storage.read_bytes(quote.prepared_key)))
        self.assertEqual(prepared.mode, "RGBA")  # tone, line-art ink, subject mask (#308)
        data = self.poll(quote).data
        self.assertEqual(data["status"], "ready")
        self.assertIn("token=", data["prepared_url"])
        self.assertNotIn("photo_key", data)

    def test_consent_and_turnstile_are_required(self):
        self.assertEqual(self.create(consent=False).status_code, 400)
        with override_settings(TURNSTILE_ALLOW_FAKE=False):
            self.assertEqual(self.create().status_code, 400)
        self.assertEqual(self.create(photo_content_type="image/gif").status_code, 400)
        self.assertFalse(HoneycombQuote.objects.exists())

    def test_submit_checks_the_photo_and_the_status(self):
        res = self.create()
        quote = HoneycombQuote.objects.get(token=res.data["token"])
        res = self.submit(quote)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "photo_missing"))
        storage.put_bytes(quote.photo_key, b"", "image/jpeg")
        self.assertEqual(self.submit(quote).data["error"]["code"], "file_empty")
        with mock.patch.object(services, "MAX_PHOTO_BYTES", 10):
            storage.put_bytes(quote.photo_key, jpeg(), "image/jpeg")
            self.assertEqual(self.submit(quote).data["error"]["code"], "file_too_large")
        self.assertEqual(self.submit(quote).status_code, 202)
        res = self.submit(quote)  # twice
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))

    def test_an_expired_quote_takes_no_upload(self):
        quote = self.uploaded()
        HoneycombQuote.objects.filter(pk=quote.pk).update(expires_at=timezone.now() - datetime.timedelta(minutes=1))
        res = self.submit(quote)
        self.assertEqual((res.status_code, res.data["error"]["fields"]["status"]), (409, "expired"))
        self.assertEqual(self.client.post(f"{BASE}quotes/{quote.token}/upload-links/").status_code, 409)

    def test_fresh_upload_links_while_waiting(self):
        quote = HoneycombQuote.objects.get(token=self.create().data["token"])
        res = self.client.post(f"{BASE}quotes/{quote.token}/upload-links/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("photo_upload_url", res.data)

    def test_not_an_image_fails_with_a_customer_message_and_a_staff_reason(self):
        quote = self.uploaded(b"not an image at all")
        self.submit(quote)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "failed")
        self.assertIn("Not a readable image", quote.failure_reason)
        data = self.poll(quote).data
        self.assertEqual(data["message"], services.FAILED_MESSAGE)
        self.assertNotIn("readable", data["message"])
        self.assertEqual(self.prepare.call_count, 0)

    def test_a_passing_error_is_retried_once(self):
        quote = self.uploaded()
        self.prepare.side_effect = [OSError("storage hiccup"), fake_prepare(synthetic_photo())]
        with self.assertLogs("apps.honeycomb.services", logging.WARNING):
            self.submit(quote)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "ready")

    def test_a_quote_stuck_preparing_fails_on_the_next_poll_and_alerts(self):
        quote = self.uploaded()
        with mock.patch("apps.honeycomb.tasks.prepare_photo.delay"):  # the worker never runs it
            self.submit(quote)
        HoneycombQuote.objects.filter(pk=quote.pk).update(updated_at=timezone.now() - datetime.timedelta(hours=7))
        with self.assertLogs("apps.core.alerts", logging.ERROR), self.captureOnCommitCallbacks(execute=True):
            data = self.poll(quote).data
        self.assertEqual(data["status"], "failed")
        quote.refresh_from_db()
        self.assertEqual(quote.failure_reason, "[ours] The honeycomb worker never started this quote: is it running?")

    def test_a_late_upload_to_the_old_link_cannot_swap_the_sealed_photo(self):
        quote = self.uploaded()
        upload_key = quote.photo_key
        with mock.patch("apps.honeycomb.tasks.prepare_photo.delay"):
            self.submit(quote)
        quote.refresh_from_db()
        sealed = storage.read_bytes(quote.photo_key)
        storage.put_bytes(upload_key, b"something else", "image/jpeg")  # the link still works for a while
        self.assertEqual(storage.read_bytes(quote.photo_key), sealed)
        self.assertNotEqual(quote.photo_key, upload_key)

    def test_the_size_is_taken_from_what_is_read_not_an_earlier_head(self):
        quote = self.uploaded()
        with mock.patch.object(services, "MAX_PHOTO_BYTES", 100),                 mock.patch.object(storage, "size", return_value=10):  # a HEAD that lied (swap in between)
            res = self.submit(quote)
        self.assertEqual(res.data["error"]["code"], "file_too_large")

    def test_too_many_pixels_or_another_format_fail_without_decoding(self):
        for name, data in (("pixels", jpeg()), ("tiff", self.tiff())):
            with self.subTest(name), mock.patch.object(services, "MAX_PHOTO_PIXELS",
                                                       100 if name == "pixels" else services.MAX_PHOTO_PIXELS):
                quote = self.uploaded(data)
                self.submit(quote)
                quote.refresh_from_db()
                self.assertEqual(quote.status, "failed")
                self.assertEqual(self.poll(quote).data["message"], services.FAILED_MESSAGE)
        self.assertEqual(self.prepare.call_count, 0)

    @staticmethod
    def tiff():
        buf = io.BytesIO()
        synthetic_photo().save(buf, "TIFF")
        return buf.getvalue()

    def test_a_worker_that_died_fails_with_a_message_that_does_not_blame_the_photo(self):
        quote = self.uploaded()
        with mock.patch("apps.honeycomb.tasks.prepare_photo.delay"):
            self.submit(quote)
        HoneycombQuote.objects.filter(pk=quote.pk).update(
            prepare_started_at=timezone.now() - datetime.timedelta(minutes=21))
        with self.assertLogs("apps.core.alerts", logging.ERROR), self.captureOnCommitCallbacks(execute=True):
            data = self.poll(quote).data
        self.assertEqual((data["status"], data["message"]), ("failed", services.OUR_FAULT_MESSAGE))

    def test_a_quote_past_its_time_expires_on_read_without_an_alert(self):
        quote = self.uploaded()
        self.submit(quote)
        HoneycombQuote.objects.filter(pk=quote.pk).update(expires_at=timezone.now() - datetime.timedelta(hours=1))
        data = self.poll(quote).data
        self.assertEqual((data["status"], data["prepared_url"]), ("expired", None))

    def test_a_prepare_that_finishes_after_the_quote_changed_drops_its_file(self):
        quote = self.uploaded()

        def fail_meanwhile(photo, **kwargs):
            HoneycombQuote.objects.filter(pk=quote.pk).update(status="failed")
            return fake_prepare(photo)

        self.prepare.side_effect = fail_meanwhile
        with self.captureOnCommitCallbacks(execute=True):
            self.submit(quote)
        quote.refresh_from_db()
        self.assertEqual((quote.status, quote.prepared_key), ("failed", ""))
        self.assertFalse(storage.exists(f"store/honeycomb/{quote.token}/checked/prepared.png"))

    def test_unknown_tokens_are_404(self):
        self.assertEqual(self.client.get(f"{BASE}quotes/00000000-0000-4000-8000-000000000000/").status_code, 404)

    def test_creating_quotes_is_throttled(self):
        from rest_framework.throttling import ScopedRateThrottle

        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES",
                               {**ScopedRateThrottle.THROTTLE_RATES, "store_quote": "2/hour",
                                "store_quote_submit": "1/hour"}):
            codes = [self.create().status_code for _ in range(3)]
            quote = HoneycombQuote.objects.first()
            links = [self.client.post(f"{BASE}quotes/{quote.token}/upload-links/").status_code for _ in range(2)]
        self.assertEqual(codes, [201, 201, 429])
        self.assertEqual(links, [200, 429])


class PurgeTests(QuoteFixture):
    def expire(self, quote, days=3):
        HoneycombQuote.objects.filter(pk=quote.pk).update(expires_at=timezone.now() - datetime.timedelta(days=days))

    def test_expired_quotes_lose_their_files_and_ordered_ones_keep_them(self):
        ready = self.uploaded()
        self.submit(ready)
        never_submitted = self.uploaded()
        ordered = self.uploaded()
        self.submit(ordered)
        HoneycombQuote.objects.filter(pk=ordered.pk).update(status="ordered")
        fresh = self.uploaded()
        for q in (ready, never_submitted, ordered):
            self.expire(q)
        ready.refresh_from_db()
        ordered.refresh_from_db()
        ready_files = [ready.photo_key, ready.prepared_key]
        self.assertTrue(all(ready_files) and all(storage.exists(k) for k in ready_files))
        result = services.purge_quotes()
        self.assertEqual(result, {"purged": 2, "failed": 0})
        for q in (ready, never_submitted):
            q.refresh_from_db()
            self.assertEqual((q.status, q.photo_key, q.prepared_key), ("expired", "", ""))
        self.assertFalse(storage.exists(f"store/honeycomb/{never_submitted.token}/photo.jpg"))
        self.assertFalse(any(storage.exists(k) for k in ready_files))
        ordered.refresh_from_db()
        self.assertTrue(storage.exists(ordered.prepared_key))
        fresh.refresh_from_db()
        self.assertEqual(fresh.status, "awaiting_upload")
        self.assertEqual(services.purge_quotes(), {"purged": 0, "failed": 0})  # safe to run again

    def test_a_prepared_image_whose_key_was_never_saved_is_purged_too(self):
        quote = self.uploaded()
        orphan = f"store/honeycomb/{quote.token}/checked/prepared.png"
        storage.put_bytes(orphan, b"png", "image/png")  # a worker died after writing it
        self.expire(quote)
        services.purge_quotes()
        self.assertFalse(storage.exists(orphan))

    def test_a_storage_failure_keeps_the_keys_and_alerts(self):
        quote = self.uploaded()
        self.submit(quote)
        self.expire(quote)
        with mock.patch.object(storage, "delete_folder", side_effect=OSError("down")), \
                self.assertLogs("apps.core.alerts", logging.ERROR):
            self.assertEqual(services.purge_quotes(), {"purged": 0, "failed": 1})
        quote.refresh_from_db()
        self.assertEqual(quote.status, "ready")
        self.assertTrue(quote.prepared_key)
