from django.test import override_settings
from rest_framework.test import APITestCase

from apps.core.models import SyncEvent
from apps.core.tests.test_tasks import EagerTestCase
from apps.fulfilment import services
from apps.fulfilment.carriers.fake import SIGNATURE_HEADER, FakeCarrier, sign
from apps.fulfilment.models import ShipmentEvent

from .test_ship import ShipFixture

URL = "/api/v1/hooks/shipping/"
HEADER = f"HTTP_{SIGNATURE_HEADER.upper().replace('-', '_')}"


@override_settings(SHIPPING_WEBHOOK_SECRET="hook-secret")
class ShippingWebhookTests(ShipFixture, EagerTestCase, APITestCase):
    def setUp(self):
        super().setUp()
        order = self.ready_order()
        self.shipment = services.ship_order(actor=self.owner, order_id=order.pk, weight_g=380, dimensions_cm=[20, 15, 8])
        self.order = order
        self.n = 0

    def hook(self, status, awb=None, time="2026-11-20T09:00:00Z", event_id=None, signature=None, body=None):
        self.n += 1
        body = body or FakeCarrier.webhook_body(event_id or f"evt-{self.n}", awb or self.shipment.awb, status, time, "Kochi")
        headers = {HEADER: signature if signature is not None else sign(body)}
        with self.captureOnCommitCallbacks(execute=True):  # the Celery task runs after commit
            return self.client.post(URL, data=body, content_type="application/json", **headers)

    def refresh(self):
        self.shipment.refresh_from_db()
        self.order.refresh_from_db()

    def test_bad_or_missing_signature_is_401_and_nothing_stored(self):
        body = FakeCarrier.webhook_body("evt-x", self.shipment.awb, "Delivered", "2026-11-20T09:00:00Z")
        for signature in ("0" * 64, ""):
            res = self.client.post(URL, data=body, content_type="application/json", **{HEADER: signature})
            self.assertEqual(res.status_code, 401, signature)
            self.assertEqual(res.data["error"]["code"], "not_authenticated")
        self.assertFalse(SyncEvent.objects.exists())
        self.refresh()
        self.assertEqual(self.shipment.status, "created")

    def test_staff_token_is_not_enough(self):
        login = self.client.post("/api/v1/auth/login/", {"username": "owner", "password": "pw12345"}, format="json")
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {login.data['token']}")
        body = FakeCarrier.webhook_body("evt-y", self.shipment.awb, "Delivered", "2026-11-20T09:00:00Z")
        self.assertEqual(self.client.post(URL, data=body, content_type="application/json").status_code, 401)
        self.assertFalse(SyncEvent.objects.exists())

    def test_malformed_payload_is_400_and_not_stored(self):
        res = self.hook("In Transit", body=b'{"awb": "x"}')
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "bad_payload"))
        self.assertFalse(SyncEvent.objects.exists())

    def test_in_transit_then_delivered(self):
        res = self.hook("In Transit", time="2026-11-19T10:00:00Z")
        self.assertEqual((res.status_code, res.data["status"]), (200, "received"))
        self.refresh()
        self.assertEqual(self.shipment.status, "in_transit")
        self.assertEqual(SyncEvent.objects.get(external_id="evt-1").status, "applied")

        self.hook("Delivered", time="2026-11-20T09:00:00Z")
        self.refresh()
        self.assertEqual((self.shipment.status, self.order.status), ("delivered", "delivered"))
        self.assertEqual(self.shipment.delivered_at.isoformat(), "2026-11-20T09:00:00+00:00")
        events = list(self.shipment.events.order_by("occurred_at").values_list("status", "location"))
        self.assertEqual(events, [("In Transit", "Kochi"), ("Delivered", "Kochi")])

    def test_repeated_event_changes_nothing(self):
        self.hook("In Transit", event_id="evt-same")
        res = self.hook("In Transit", event_id="evt-same")
        self.assertEqual((res.status_code, res.data["status"]), (200, "duplicate"))
        self.assertEqual(ShipmentEvent.objects.count(), 1)
        self.assertEqual(SyncEvent.objects.count(), 1)

    def test_status_never_moves_back(self):
        self.hook("Delivered", time="2026-11-20T09:00:00Z")
        self.hook("In Transit", time="2026-11-20T11:00:00Z")  # late, out-of-order scan
        self.refresh()
        self.assertEqual((self.shipment.status, self.order.status), ("delivered", "delivered"))
        self.assertEqual(ShipmentEvent.objects.count(), 2)  # still recorded as history

    def test_rto_marks_shipment(self):
        self.hook("In Transit")
        self.hook("RTO Initiated")
        self.refresh()
        self.assertEqual((self.shipment.status, self.order.status), ("rto", "shipped"))

    def test_unmapped_status_is_kept_as_event_only(self):
        self.hook("Shipment Booked")
        self.refresh()
        self.assertEqual(self.shipment.status, "created")
        self.assertEqual(ShipmentEvent.objects.get().status, "Shipment Booked")

    def test_unknown_awb_fails_event_with_error(self):
        res = self.hook("In Transit", awb="NOPE123")
        self.assertEqual(res.status_code, 200)  # stored and answered; applying failed later
        event = SyncEvent.objects.get()
        self.assertEqual(event.status, "failed")
        self.assertIn("No shipment with AWB NOPE123", event.error)
        self.assertFalse(ShipmentEvent.objects.exists())

    def test_picked_up_then_lost_is_final(self):
        self.hook("Picked Up")
        self.refresh()
        self.assertEqual(self.shipment.status, "picked_up")
        self.hook("Lost")
        self.hook("Delivered")  # a final status does not change any more
        self.refresh()
        self.assertEqual((self.shipment.status, self.order.status), ("lost", "shipped"))

    def test_delivery_does_not_touch_an_order_that_is_no_longer_shipped(self):
        from apps.sales.models import SalesOrder

        SalesOrder.objects.filter(pk=self.order.pk).update(status="returned")
        self.hook("Delivered")
        self.refresh()
        self.assertEqual((self.shipment.status, self.order.status), ("delivered", "returned"))

    def test_too_long_or_empty_event_id_is_400(self):
        for event_id in ("x" * 121, ""):
            body = FakeCarrier.webhook_body(event_id, self.shipment.awb, "Delivered", "2026-11-20T09:00:00Z")
            res = self.hook("Delivered", body=body)
            self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "bad_payload"), len(event_id))
        self.assertFalse(SyncEvent.objects.exists())

    def test_form_post_refused(self):
        body = "id=evt-f&awb=x&status=Delivered&time=2026-11-20T09:00:00Z"
        res = self.client.post(URL, data=body, content_type="application/x-www-form-urlencoded",
                               **{HEADER: sign(body.encode())})
        self.assertEqual(res.status_code, 415)
        self.assertFalse(SyncEvent.objects.exists())

    @override_settings(SHIPPING_CARRIER="nobody")
    def test_config_error_is_refused_and_alerted(self):
        body = FakeCarrier.webhook_body("evt-c", self.shipment.awb, "Delivered", "2026-11-20T09:00:00Z")
        with self.assertLogs("apps.core.alerts", level="ERROR") as logs:
            res = self.client.post(URL, data=body, content_type="application/json", **{HEADER: sign(body)})
        self.assertEqual(res.status_code, 401)
        self.assertIn("Owner alert", logs.output[0])

    def test_failed_event_sent_again_is_retried(self):
        self.hook("In Transit", awb="LATE-AWB", event_id="evt-late")
        self.shipment.awb = "LATE-AWB"
        self.shipment.save()
        res = self.hook("In Transit", awb="LATE-AWB", event_id="evt-late")
        self.assertEqual(res.data["status"], "received")
        self.assertEqual(SyncEvent.objects.get().status, "applied")



class RecordEventTests(EagerTestCase):
    def test_new_received_failed_and_applied(self):
        from apps.core import sync

        first = sync.record_event("fake", "e1", {"a": 1})
        self.assertEqual(first.status, "received")
        self.assertEqual(sync.record_event("fake", "e1", {"a": 1}).pk, first.pk)  # still received: same row
        SyncEvent.objects.filter(pk=first.pk).update(status="failed")
        self.assertEqual(sync.record_event("fake", "e1", {"a": 1}).pk, first.pk)  # failed: applied again
        SyncEvent.objects.filter(pk=first.pk).update(status="applied")
        self.assertIsNone(sync.record_event("fake", "e1", {"a": 1}))  # applied: ignored
        self.assertEqual(SyncEvent.objects.count(), 1)

    def test_concurrent_insert_returns_the_winner(self):
        from unittest import mock

        from django.db.models import QuerySet

        from apps.core import sync

        winner = SyncEvent.objects.create(source="fake", external_id="e2")
        with mock.patch.object(QuerySet, "first", return_value=None):  # our lookup missed the other insert
            got = sync.record_event("fake", "e2", {})
        self.assertEqual(got.pk, winner.pk)
