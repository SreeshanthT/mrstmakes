"""Polling and accepting a quote (docs/06 "GET /store/lithophane/quotes/{token}/"; #165)."""
import datetime
from decimal import Decimal
from unittest import mock

from django.utils import timezone

from apps.core import storage
from apps.production.slicer import SliceResult
from apps.store import services
from apps.store.models import LithophaneQuote
from apps.store.tests.test_quotes import URL, QuoteFixture
from apps.store.tests.test_slice_quote import FAKE_3MF, PHOTO


class PollTests(QuoteFixture):
    def setUp(self):
        super().setUp()
        res = self.create()
        self.quote = LithophaneQuote.objects.get(token=res.data["token"])
        self.url = f"{URL}{self.quote.token}/"
        storage.put_bytes(self.quote.photo_key, PHOTO, "image/png")
        storage.put_bytes(self.quote.preview_key, PHOTO, "image/png")
        with mock.patch("apps.store.tasks.slice_quote.delay"), self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{self.url}submit/")

    def slice(self, factor=1.0):
        q = LithophaneQuote.objects.get(pk=self.quote.pk)
        result = SliceResult(minutes=int(q.est_minutes * factor), grams=float(q.est_grams) * factor, layers=1,
                             gcode_3mf=FAKE_3MF)
        with mock.patch("apps.production.slicer.slice_stl", return_value=result):
            services.run_quote_slice(q.pk)

    def test_slicing_then_ready_without_keys_or_costs(self):
        res = self.client.get(self.url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.data["status"], res.data["final_price"]), ("slicing", None))
        self.slice()
        data = self.client.get(self.url).data
        self.assertEqual(data["status"], "ready")
        self.assertIsNotNone(data["final_price"])
        self.assertFalse(data["needs_acceptance"])  # within 10 %: accepted already
        self.assertEqual(set(data), {"token", "status", "size", "design", "est_price", "final_price", "needs_acceptance",
                                     "expires_at", "preview_url", "message"})
        self.assertEqual(data["size"], {"id": self.size.pk, "name": "10 x 15 cm"})
        body = str(data)
        for secret in ("store/quotes", "grams", "minutes", "failure", "cost"):
            self.assertNotIn(secret, body.replace(data["preview_url"], ""))
        self.assertIn("token=", data["preview_url"])  # a signed, short-lived link

    def test_a_dear_final_price_needs_acceptance_then_accept_works(self):
        self.slice(factor=2)
        data = self.client.get(self.url).data
        self.assertTrue(data["needs_acceptance"])
        res = self.client.post(f"{self.url}accept/")
        self.assertEqual((res.status_code, res.data["needs_acceptance"]), (200, False))
        first = LithophaneQuote.objects.get(pk=self.quote.pk).price_accepted_at
        self.assertIsNotNone(first)
        self.client.post(f"{self.url}accept/")
        self.assertEqual(LithophaneQuote.objects.get(pk=self.quote.pk).price_accepted_at, first)

    def test_accept_needs_a_ready_quote(self):
        res = self.client.post(f"{self.url}accept/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))

    def test_expired_reads_expired_and_cannot_be_accepted(self):
        self.slice(factor=2)
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(expires_at=timezone.now())
        data = self.client.get(self.url).data
        self.assertEqual((data["status"], data["needs_acceptance"], data["preview_url"]), ("expired", False, None))
        self.assertEqual(LithophaneQuote.objects.get(pk=self.quote.pk).status, "expired")  # saved, not only shown
        res = self.client.post(f"{self.url}accept/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "quote_expired"))

    def test_an_ordered_quote_never_expires(self):
        self.slice()
        now = timezone.now()
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(status="ordered", price_accepted_at=now,
                                                                expires_at=now - datetime.timedelta(days=1))
        self.assertEqual(self.client.get(self.url).data["status"], "ordered")

    def test_a_slice_stuck_too_long_fails_with_an_alert_and_a_plain_message(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(
            slice_started_at=timezone.now() - datetime.timedelta(minutes=31))
        with self.assertLogs("apps.core.alerts", "ERROR") as alerts, self.captureOnCommitCallbacks(execute=True):
            data = self.client.get(self.url).data
        self.assertEqual((data["status"], data["message"]), ("failed", services.FAILED_MESSAGE))
        self.assertIn(str(self.quote.token), alerts.output[0])
        self.assertEqual(LithophaneQuote.objects.get(pk=self.quote.pk).failure_reason, "The slice did not finish.")
        self.assertNotIn("did not finish", str(data))  # the reason stays with staff

    def test_a_young_slice_is_left_alone(self):
        self.assertEqual(self.client.get(self.url).data["status"], "slicing")

    def test_no_preview_no_link(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(preview_key="")
        self.assertIsNone(self.client.get(self.url).data["preview_url"])

    def test_unknown_token(self):
        self.assertEqual(self.client.get(f"{URL}00000000-0000-4000-8000-000000000000/").status_code, 404)
        self.assertEqual(self.client.post(f"{URL}00000000-0000-4000-8000-000000000000/accept/").status_code, 404)

    def test_est_price_is_shown(self):
        self.assertEqual(Decimal(self.client.get(self.url).data["est_price"]),
                         LithophaneQuote.objects.get(pk=self.quote.pk).est_price)


class PollSelfReviewTests(PollTests):
    def test_waiting_in_the_queue_is_not_stuck(self):
        # submitted 2 hours ago, the worker has not reached it yet: still slicing, no alert
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(updated_at=timezone.now() - datetime.timedelta(hours=2))
        self.assertEqual(self.client.get(self.url).data["status"], "slicing")

    def test_a_queue_never_served_fails_after_6_hours(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(updated_at=timezone.now() - datetime.timedelta(hours=7))
        with self.assertLogs("apps.core.alerts", "ERROR"), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.get(self.url).data["status"], "failed")
        self.assertEqual(LithophaneQuote.objects.get(pk=self.quote.pk).failure_reason,
                         "The slicer never started this quote.")

    def test_the_worker_marks_the_start(self):
        self.slice()
        self.assertIsNotNone(LithophaneQuote.objects.get(pk=self.quote.pk).slice_started_at)

    def test_accept_on_a_stuck_quote_saves_failed_and_alerts_once(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(
            slice_started_at=timezone.now() - datetime.timedelta(minutes=45))
        with self.assertLogs("apps.core.alerts", "ERROR") as alerts, self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{self.url}accept/")
        self.assertEqual((res.status_code, res.data["error"]["fields"]), (409, {"status": "failed"}))
        self.assertEqual(LithophaneQuote.objects.get(pk=self.quote.pk).status, "failed")  # kept despite the 409
        self.assertEqual(len(alerts.output), 1)
        with self.assertNoLogs("apps.core.alerts", "ERROR"), self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{self.url}accept/")  # already failed: no second alert

    def test_accept_past_expiry_saves_expired(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(expires_at=timezone.now())
        res = self.client.post(f"{self.url}accept/")
        self.assertEqual(res.data["error"]["code"], "quote_expired")
        self.assertEqual(LithophaneQuote.objects.get(pk=self.quote.pk).status, "expired")

    def test_expired_and_stuck_gives_no_alert(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(
            expires_at=timezone.now(), slice_started_at=timezone.now() - datetime.timedelta(hours=1))
        with self.assertNoLogs("apps.core.alerts", "ERROR"), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.get(self.url).data["status"], "expired")

    def test_no_preview_link_before_submit(self):
        res = self.create()
        self.assertIsNone(self.client.get(f"{URL}{res.data['token']}/").data["preview_url"])

    def test_needs_acceptance_at_the_10_percent_line(self):
        from apps.store.services import _finish

        q = LithophaneQuote.objects.get(pk=self.quote.pk)
        base = {"stl_key": "", "sliced_3mf_key": "", "final_grams": Decimal("1"), "final_minutes": 1}
        for final, needs in ((q.est_price * Decimal("1.10"), False), (q.est_price * Decimal("1.10") + 1, True)):
            with self.subTest(final=final):
                LithophaneQuote.objects.filter(pk=q.pk).update(status="slicing", price_accepted_at=None)
                _finish(q.pk, {**base, "final_price": final.quantize(Decimal("0.01"))})
                self.assertEqual(self.client.get(self.url).data["needs_acceptance"], needs)
