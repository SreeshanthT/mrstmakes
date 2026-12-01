"""Razorpay payment webhook (docs/06 "POST /hooks/razorpay/"; #176). Signed with the fake gateway's secret."""
import json
from unittest import mock

from django.test import override_settings

from apps.core.models import SyncEvent
from apps.core.tasks import retry_failed_sync_events
from apps.sales.models import SalesOrder
from apps.sales.payments import fake
from apps.store.models import LithophaneQuote

from .test_orders import OrderFixture

URL = "/api/v1/hooks/razorpay/"


def event(name, order_id, amount=34900, payment_id="pay_1", currency="INR"):
    return {"entity": "event", "event": name, "created_at": 1764640000,
            "payload": {"payment": {"entity": {"id": payment_id, "order_id": order_id, "amount": amount,
                                               "currency": currency, "status": "captured",
                                               "captured_at": 1764640000}}}}


@override_settings(RAZORPAY_WEBHOOK_SECRET="", RAZORPAY_KEY_SECRET="")
class HookFixture(OrderFixture):
    def setUp(self):
        super().setUp()
        self.placed = self.order().data
        self.ref = self.placed["razorpay_order_id"]

    def post(self, payload, event_id="evt_1", signature=None):
        body = json.dumps(payload).encode()
        headers = {"HTTP_X_RAZORPAY_EVENT_ID": event_id,
                   "HTTP_X_RAZORPAY_SIGNATURE": fake.sign_webhook(body) if signature is None else signature}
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


class PaidTests(HookFixture):
    def test_a_captured_payment_marks_the_order_paid_and_confirms_it(self):
        res = self.post(event("payment.captured", self.ref))
        self.assertEqual((res.status_code, res.data["status"]), (200, "received"))
        stored = SyncEvent.objects.get()
        self.assertEqual((stored.source, stored.external_id, stored.status), ("razorpay", "evt_1", "applied"))
        order = self.the_order()
        self.assertEqual((order.payment_status, order.payment_id, order.status), ("paid", "pay_1", "in_production"))  # made to order: confirmed, then in production
        self.assertEqual(int(order.paid_at.timestamp()), 1764640000)

    def test_a_replay_and_the_order_paid_event_change_nothing(self):
        self.post(event("payment.captured", self.ref))
        replay = self.post(event("payment.captured", self.ref))
        self.assertEqual(replay.data["status"], "duplicate")
        also = self.post(event("order.paid", self.ref), event_id="evt_2")
        self.assertEqual(also.status_code, 200)
        self.assertEqual(SyncEvent.objects.get(external_id="evt_2").status, "applied")
        order = self.the_order()
        self.assertEqual((order.payment_status, order.status), ("paid", "in_production"))

    def test_a_second_payment_alerts_the_owner(self):
        self.post(event("payment.captured", self.ref))
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.post(event("payment.captured", self.ref, payment_id="pay_2"), event_id="evt_2")
        self.assertIn("paid twice", logs.output[0])
        self.assertEqual(self.the_order().payment_id, "pay_1")

    def test_a_wrong_amount_fails_with_an_alert(self):
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.post(event("payment.captured", self.ref, amount=100))
        self.assertIn("not applied", logs.output[0])
        self.assertEqual(SyncEvent.objects.get().status, "failed")
        self.assertEqual(self.the_order().payment_status, "pending")

    def test_an_unknown_order_fails_and_the_nightly_retry_applies_it_later(self):
        self.post(event("payment.captured", "order_LATER"))
        stored = SyncEvent.objects.get()
        self.assertEqual(stored.status, "failed")
        SalesOrder.objects.filter(pk=self.the_order().pk).update(payment_ref="order_LATER")
        self.assertEqual(retry_failed_sync_events()["still_failed"], 0)
        stored.refresh_from_db()
        self.assertEqual(stored.status, "applied")
        self.assertEqual(self.the_order().payment_status, "paid")

    def test_a_failed_payment_is_only_stored(self):
        res = self.post(event("payment.failed", self.ref))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(SyncEvent.objects.get().status, "applied")
        self.assertEqual(self.the_order().payment_status, "pending")

    def test_a_payment_after_the_unpaid_cancel_is_recorded_and_alerted(self):
        SalesOrder.objects.filter(pk=self.the_order().pk).update(status="cancelled")
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            res = self.post(event("payment.captured", self.ref))
        self.assertEqual(res.status_code, 200)
        self.assertIn("after it was cancelled", logs.output[0])
        order = self.the_order()
        self.assertEqual((order.status, order.payment_status, order.payment_id), ("cancelled", "paid", "pay_1"))
        self.assertEqual(SyncEvent.objects.get().status, "applied")
        quote = LithophaneQuote.objects.get(pk=self.quote.pk)
        self.assertEqual(quote.status, "ordered")  # a paid order's photo is not let go

    def test_a_confirm_that_fails_keeps_the_payment(self):
        from apps.core.exceptions import DomainError
        with mock.patch("apps.sales.services.confirm_order", side_effect=DomainError("x", "boom")), \
                self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.post(event("payment.captured", self.ref))
        self.assertIn("could not be confirmed", logs.output[0])
        order = self.the_order()
        self.assertEqual((order.payment_status, order.status), ("paid", "new"))
