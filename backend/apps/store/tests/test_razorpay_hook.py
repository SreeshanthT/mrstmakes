"""Razorpay payment webhook (docs/06 "POST /hooks/razorpay/"; #176). Signed with the fake gateway's secret."""
import datetime
import json
import tempfile
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from apps.core import storage
from apps.core.models import SyncEvent
from apps.core.tasks import retry_failed_sync_events
from apps.sales.models import SalesOrder
from apps.sales.payments import fake
from apps.store import services as store
from apps.store.models import LithophaneQuote

from .test_orders import OrderFixture

URL = "/api/v1/hooks/razorpay/"
PAID_TS = 1764640000


def event(name, order_id, amount=34900, payment_id="pay_1", currency="INR", created_at=PAID_TS):
    """The shape Razorpay sends: the payment entity has created_at and captured, no capture time."""
    entity = {"id": payment_id, "entity": "payment", "amount": amount, "currency": currency, "status": "captured",
              "captured": True, "created_at": created_at}
    if order_id is not None:
        entity["order_id"] = order_id
    return {"entity": "event", "event": name, "created_at": PAID_TS + 5, "payload": {"payment": {"entity": entity}}}


@override_settings(RAZORPAY_WEBHOOK_SECRET="", RAZORPAY_KEY_SECRET="")
class HookFixture(OrderFixture):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()  # confirming copies the quote's photo to the unit (#177)
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        super().setUp()
        storage.put_bytes(self.quote.photo_key, b"photo")
        self.placed = self.order().data
        self.ref = self.placed["razorpay_order_id"]

    def post(self, payload, event_id="evt_1", signature=None):
        body = json.dumps(payload).encode()
        headers = {"HTTP_X_RAZORPAY_SIGNATURE": fake.sign_webhook(body) if signature is None else signature}
        if event_id:
            headers["HTTP_X_RAZORPAY_EVENT_ID"] = event_id
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.generic("POST", URL, body, content_type="application/json", **headers)

    def the_order(self):
        return SalesOrder.objects.get(order_no=self.placed["order_no"])


class SignatureTests(HookFixture):
    def test_a_bad_or_missing_signature_is_401_and_nothing_is_stored(self):
        for signature in ("0" * 64, ""):
            with self.subTest(signature=signature):
                res = self.post(event("payment.captured", self.ref), signature=signature)
                self.assertEqual(res.status_code, 401)
        self.assertFalse(SyncEvent.objects.exists())
        self.assertEqual(self.the_order().payment_status, "pending")

    def test_a_body_that_is_not_an_event_is_400(self):
        res = self.post(["not", "an", "event"])
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "bad_payload"))
        self.assertFalse(SyncEvent.objects.exists())

    def test_without_an_event_id_the_event_and_payment_identify_it(self):
        self.post(event("payment.captured", self.ref), event_id="")
        self.assertEqual(SyncEvent.objects.get().external_id, "payment.captured:pay_1")
        self.assertEqual(self.post(event("payment.captured", self.ref), event_id="").data["status"], "duplicate")


class PaidTests(HookFixture):
    def test_a_captured_payment_marks_the_order_paid_and_confirms_it(self):
        res = self.post(event("payment.captured", self.ref))
        self.assertEqual((res.status_code, res.data["status"]), (200, "received"))
        stored = SyncEvent.objects.get()
        self.assertEqual((stored.source, stored.external_id, stored.status), ("razorpay", "evt_1", "applied"))
        order = self.the_order()
        # made to order: confirmed, then in production at once
        self.assertEqual((order.payment_status, order.payment_id, order.status), ("paid", "pay_1", "in_production"))
        self.assertEqual(order.payment_method, "razorpay")
        self.assertEqual(int(order.paid_at.timestamp()), PAID_TS)  # the payment's time, not the hook's

    def test_paid_at_falls_back_to_the_event_time(self):
        self.post(event("payment.captured", self.ref, created_at=None))
        self.assertEqual(int(self.the_order().paid_at.timestamp()), PAID_TS + 5)

    def test_a_replay_and_the_order_paid_event_change_nothing(self):
        self.post(event("payment.captured", self.ref))
        replay = self.post(event("payment.captured", self.ref))
        self.assertEqual(replay.data["status"], "duplicate")
        also = self.post(event("order.paid", self.ref), event_id="evt_2")
        self.assertEqual(also.status_code, 200)
        self.assertEqual(SyncEvent.objects.get(external_id="evt_2").status, "applied")
        order = self.the_order()
        self.assertEqual((order.payment_status, order.status), ("paid", "in_production"))

    def test_a_refunded_order_stays_refunded(self):
        self.post(event("payment.captured", self.ref))
        SalesOrder.objects.filter(pk=self.the_order().pk).update(payment_status="refunded")
        self.post(event("order.paid", self.ref), event_id="evt_2")  # late, same payment
        self.assertEqual(self.the_order().payment_status, "refunded")

    def test_a_second_payment_alerts_the_owner(self):
        self.post(event("payment.captured", self.ref))
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.post(event("payment.captured", self.ref, payment_id="pay_2"), event_id="evt_2")
        self.assertIn("another payment pay_2", logs.output[0])
        self.assertEqual(self.the_order().payment_id, "pay_1")

    def test_a_wrong_amount_or_currency_alerts_once_and_is_not_retried(self):
        for i, over in enumerate(({"amount": 100}, {"currency": "USD"})):
            with self.subTest(over), self.assertLogs("apps.core.alerts", "ERROR") as logs:
                self.post(event("payment.captured", self.ref, **over), event_id=f"evt_{i}")
                self.assertIn("was not applied", logs.output[0])
        self.assertFalse(SyncEvent.objects.exclude(status="applied").exists())
        self.assertEqual(retry_failed_sync_events()["retried"], 0)  # nothing to alert about every night
        self.assertEqual(self.the_order().payment_status, "pending")

    def test_payments_that_are_not_ours_are_ignored(self):
        self.post(event("payment.captured", "order_FROM_A_PAYMENT_LINK"), event_id="evt_1")
        self.post(event("payment.captured", None), event_id="evt_2")  # a QR code payment: no order at all
        self.assertFalse(SyncEvent.objects.exclude(status="applied").exists())
        self.assertEqual(self.the_order().payment_status, "pending")

    def test_a_failed_payment_is_only_stored(self):
        res = self.post(event("payment.failed", self.ref))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(SyncEvent.objects.get().status, "applied")
        self.assertEqual(self.the_order().payment_status, "pending")

    def test_a_payment_after_the_unpaid_cancel_keeps_the_photo_and_alerts(self):
        SalesOrder.objects.filter(pk=self.the_order().pk).update(
            placed_at=timezone.now() - datetime.timedelta(hours=25))
        self.assertEqual(store.cancel_unpaid_store_orders()["released"], 1)  # the real cancel job first
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            res = self.post(event("payment.captured", self.ref))
        self.assertEqual(res.status_code, 200)
        self.assertIn("after it was cancelled", logs.output[0])
        self.assertIn("photo is kept", logs.output[0])
        order = self.the_order()
        self.assertEqual((order.status, order.payment_status, order.payment_id), ("cancelled", "paid", "pay_1"))
        quote = LithophaneQuote.objects.get(pk=self.quote.pk)
        self.assertEqual(quote.status, "ordered")  # back from the purge while the Owner decides
        later = timezone.now() + datetime.timedelta(days=30)
        store.purge_store_quotes(now=later)
        store.cancel_unpaid_store_orders(now=later)  # a paid order's quote is never released again
        quote.refresh_from_db()
        self.assertEqual((quote.status, quote.photo_key), ("ordered", "store/quotes/x/checked/photo.jpg"))

    def test_a_payment_after_the_photo_is_gone_says_so(self):
        SalesOrder.objects.filter(pk=self.the_order().pk).update(status="cancelled")
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(status="expired", photo_key="")
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.post(event("payment.captured", self.ref))
        self.assertIn("photo was already deleted", logs.output[0])

    def test_a_confirm_that_fails_keeps_the_payment(self):
        from apps.core.exceptions import DomainError
        for i, error in enumerate((DomainError("x", "boom"), RuntimeError("bug"))):
            with self.subTest(error=type(error).__name__):
                SalesOrder.objects.filter(pk=self.the_order().pk).update(payment_status="pending", payment_id="")
                with mock.patch("apps.sales.services.confirm_order", side_effect=error), \
                        self.assertLogs("apps.core.alerts", "ERROR") as logs:
                    self.post(event("payment.captured", self.ref), event_id=f"evt_{i}")
                self.assertIn("could not be confirmed", logs.output[0])
                order = self.the_order()
                self.assertEqual((order.payment_status, order.status), ("paid", "new"))
