"""Nightly purge of expired, unpaid quotes (docs/05 "lithophane_quote", privacy; #166)."""
import datetime
from decimal import Decimal
from unittest import mock

from django.conf import settings
from django.utils import timezone

from apps.core import storage
from apps.core.models import AuditLog
from apps.store import services
from apps.store.models import LithophaneQuote
from apps.store.tests.test_quotes import QuoteFixture

PNG = b"\x89PNG" + b"x" * 50


class PurgeTests(QuoteFixture):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()

    def quote_with_files(self, *, expires_in, status="ready"):
        res = self.create()
        q = LithophaneQuote.objects.get(token=res.data["token"])
        folder = f"store/quotes/{q.token}/checked"
        keys = {"photo_key": f"{folder}/photo.jpg", "preview_key": f"{folder}/preview.png",
                "stl_key": f"{folder}/model.stl", "sliced_3mf_key": f"{folder}/sliced.gcode.3mf"}
        for key in keys.values():
            storage.put_bytes(key, PNG)
        storage.put_bytes(f"store/quotes/{q.token}/photo.jpg", PNG)  # an orphan from a late upload
        extra = {"final_price": Decimal("499"), "final_grams": Decimal("30"), "final_minutes": 200}
        if status == "ordered":
            extra |= {"price_accepted_at": self.now, "consent_at": self.now}
        LithophaneQuote.objects.filter(pk=q.pk).update(status=status, expires_at=self.now + expires_in, **keys,
                                                       **extra)
        return LithophaneQuote.objects.get(pk=q.pk), [*keys.values(), f"store/quotes/{q.token}/photo.jpg"]

    def test_an_expired_unpaid_quote_is_deleted_with_every_file(self):
        quote, files = self.quote_with_files(expires_in=-datetime.timedelta(hours=1))
        self.assertEqual(services.purge_store_quotes(now=self.now), {"purged": 1, "failed": 0})
        quote.refresh_from_db()
        self.assertEqual(quote.status, "expired")
        self.assertEqual([getattr(quote, f) for f in services.QUOTE_KEY_FIELDS], ["", "", "", ""])
        for key in files:
            self.assertFalse(storage.exists(key), key)
        row = AuditLog.objects.get(table_name="store_lithophanequote", row_id=str(quote.pk))
        self.assertEqual(row.after_json["reason"], "retention")

    def test_a_live_quote_and_an_ordered_one_are_kept(self):
        live, live_files = self.quote_with_files(expires_in=datetime.timedelta(days=1))
        ordered, ordered_files = self.quote_with_files(expires_in=-datetime.timedelta(days=3), status="ordered")
        self.assertEqual(services.purge_store_quotes(now=self.now)["purged"], 0)
        for quote, files in ((live, live_files), (ordered, ordered_files)):
            quote.refresh_from_db()
            self.assertNotEqual(quote.status, "expired")
            for key in files:
                self.assertTrue(storage.exists(key), key)

    def test_a_rerun_does_nothing_more(self):
        self.quote_with_files(expires_in=-datetime.timedelta(hours=1))
        services.purge_store_quotes(now=self.now)
        self.assertEqual(services.purge_store_quotes(now=self.now), {"purged": 0, "failed": 0})

    def test_a_storage_failure_is_alerted_and_retried_the_next_night(self):
        quote, files = self.quote_with_files(expires_in=-datetime.timedelta(hours=1))
        with mock.patch.object(storage, "delete", side_effect=OSError("S3 down")), \
                self.assertLogs("apps.core.alerts", "ERROR") as alerts:
            self.assertEqual(services.purge_store_quotes(now=self.now), {"purged": 0, "failed": 1})
        self.assertIn(str(quote.token), alerts.output[0])
        quote.refresh_from_db()
        self.assertTrue(quote.photo_key)  # kept, so the next run knows what to delete
        self.assertEqual(services.purge_store_quotes(now=self.now)["purged"], 1)
        self.assertFalse(storage.exists(files[0]))

    def test_an_unsubmitted_quote_is_purged_too(self):
        res = self.create()
        q = LithophaneQuote.objects.get(token=res.data["token"])
        storage.put_bytes(q.photo_key, PNG)
        LithophaneQuote.objects.filter(pk=q.pk).update(expires_at=self.now - datetime.timedelta(hours=1))
        services.purge_store_quotes(now=self.now)
        self.assertFalse(storage.exists(f"store/quotes/{q.token}/photo.jpg"))
        self.assertEqual(LithophaneQuote.objects.get(pk=q.pk).status, "expired")

    def test_waits_until_no_upload_link_can_still_be_live(self):
        quote, files = self.quote_with_files(expires_in=-datetime.timedelta(seconds=60))  # links last 600 s
        self.assertEqual(services.purge_store_quotes(now=self.now)["purged"], 0)
        self.assertTrue(storage.exists(files[0]))
        later = self.now + datetime.timedelta(minutes=10)
        self.assertEqual(services.purge_store_quotes(now=later)["purged"], 1)

    def test_a_quote_already_read_as_expired_still_loses_its_files(self):
        quote, files = self.quote_with_files(expires_in=-datetime.timedelta(hours=1))
        LithophaneQuote.objects.filter(pk=quote.pk).update(status="expired")  # a customer's read did this
        self.assertEqual(services.purge_store_quotes(now=self.now)["purged"], 1)
        quote.refresh_from_db()
        self.assertEqual(quote.photo_key, "")
        for key in files:
            self.assertFalse(storage.exists(key), key)

    def test_it_is_scheduled_nightly(self):
        entry = settings.CELERY_BEAT_SCHEDULE["purge-store-quotes"]
        self.assertEqual(entry["task"], "apps.store.tasks.purge_store_quotes")
