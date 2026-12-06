from datetime import datetime, timezone

from django.core.exceptions import ImproperlyConfigured
from django.test import RequestFactory, TestCase, override_settings

from apps.core.exceptions import DomainError
from apps.core.tests.factories import make_order_item, make_product
from apps.fulfilment import carriers
from apps.fulfilment.carriers.fake import SIGNATURE_HEADER, FakeCarrier, sign
from apps.fulfilment.models import Shipment


class FakeCarrierTests(TestCase):
    def setUp(self):
        self.order = make_order_item(make_product(), ref="10001").order
        self.order.order_no = "MST-10001"
        self.order.save()

    def test_default_carrier_is_fake(self):
        self.assertIsInstance(carriers.get_carrier(), FakeCarrier)

    def test_unique_awb_per_call_and_label(self):
        first = carriers.create_shipment(self.order, 380, [20, 15, 8])
        self.assertTrue(first.awb.startswith(f"FAKE{self.order.pk}-1-"))
        self.assertTrue(first.label_bytes.startswith(b"%PDF"))
        again = carriers.create_shipment(self.order, 380, [20, 15, 8])  # e.g. a concurrent retry
        self.assertNotEqual(again.awb, first.awb)
        Shipment.objects.create(order=self.order, awb=first.awb, carrier=first.carrier)
        reship = carriers.create_shipment(self.order, 380, [20, 15, 8])  # after an RTO
        self.assertTrue(reship.awb.startswith(f"FAKE{self.order.pk}-2-"))

    @override_settings(SHIPPING_ALLOW_FAKE=False)
    def test_fake_refused_unless_allowed(self):
        with self.assertRaises(ImproperlyConfigured):
            carriers.get_carrier()

    def test_every_client_status_map_is_valid(self):
        for name, client in carriers.CARRIERS.items():
            self.assertEqual(client.check_status_map(), [], name)

    @override_settings(SHIPPING_FAKE_FAIL=True)
    def test_failure_becomes_carrier_unavailable(self):
        with self.assertRaises(DomainError) as ctx:
            carriers.create_shipment(self.order, 380, [20, 15, 8])
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("carrier_unavailable", 502))

    def test_bad_weight_is_carrier_error(self):
        with self.assertRaises(DomainError) as ctx:
            carriers.create_shipment(self.order, 0, [20, 15, 8])
        self.assertEqual(ctx.exception.code, "carrier_unavailable")

    @override_settings(SHIPPING_CARRIER="nobody")
    def test_unknown_carrier_name_refused(self):
        with self.assertRaises(ImproperlyConfigured):
            carriers.get_carrier()


@override_settings(SHIPPING_WEBHOOK_SECRET="s3cret")
class FakeWebhookTests(TestCase):
    def setUp(self):
        self.fake, self.rf = FakeCarrier(), RequestFactory()
        self.body = FakeCarrier.webhook_body("evt-1", "FAKE1000101", "In Transit", "2026-11-18T10:30:00Z", "Kochi hub")

    def request(self, body, signature):
        headers = {f"HTTP_{SIGNATURE_HEADER.upper().replace('-', '_')}": signature} if signature is not None else {}
        return self.rf.post("/api/v1/hooks/shipping/", data=body, content_type="application/json", **headers)

    def test_signed_webhook_verified_and_tampered_or_unsigned_refused(self):
        self.assertTrue(self.fake.verify_webhook(self.request(self.body, sign(self.body))))
        self.assertFalse(self.fake.verify_webhook(self.request(self.body.replace(b"Kochi", b"Delhi"), sign(self.body))))
        self.assertFalse(self.fake.verify_webhook(self.request(self.body, None)))
        # a non-ASCII header is refused, not a 500
        self.assertFalse(self.fake.verify_webhook(self.request(self.body, "\u00e9" * 64)))
        signed_with_our_secret = sign(self.body)
        with override_settings(SHIPPING_WEBHOOK_SECRET="other"):
            self.assertFalse(self.fake.verify_webhook(self.request(self.body, signed_with_our_secret)))

    def test_parse_own_payload(self):
        import json

        update = self.fake.parse_webhook(json.loads(self.body))
        self.assertEqual(
            (update.external_id, update.awb, update.status, update.raw_status, update.location),
            ("evt-1", "FAKE1000101", "in_transit", "In Transit", "Kochi hub"),
        )
        self.assertEqual(update.occurred_at, datetime(2026, 11, 18, 10, 30, tzinfo=timezone.utc))
        self.assertEqual(update.raw["location"], "Kochi hub")

    def test_status_map(self):
        cases = {"picked up": "picked_up", "OUT FOR DELIVERY": "in_transit", " Delivered ": "delivered",
                 "RTO Initiated": "rto", "LOST": "lost", "Shipment Booked": None}
        for raw, expected in cases.items():
            self.assertEqual(self.fake.map_status(raw), expected, raw)

    def test_malformed_payload_is_carrier_error(self):
        naive = {"id": 1, "awb": "A", "status": "Delivered", "time": "2026-11-18T10:30:00"}
        for payload in ({}, {"id": 1, "awb": "A", "status": "Delivered", "time": "yesterday"}, None, naive):
            with self.assertRaises(carriers.CarrierError):
                self.fake.parse_webhook(payload)
