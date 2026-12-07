import tempfile
from decimal import Decimal
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APITestCase

from apps.core import storage
from apps.core.exceptions import DomainError
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.fulfilment import services
from apps.fulfilment.models import Shipment
from apps.inventory.models import StockMovement, StockReservation
from apps.inventory.services import available_for, find_mismatches
from apps.sales import services as sales
from apps.sales.models import Channel, Customer, SalesOrder


class ShipFixture:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        self.owner = make_user("owner", "Owner")
        self.dino = make_product("DSK-001", base_price=Decimal("149.00"))
        _, self.lot = finished_batch_lot(self.owner, self.dino, make_printer(), make_spool(), qty=9, good=9)
        self.customer = Customer.objects.create(name="Anu")
        self.amazon = Channel.objects.get(code="amazon")
        self.n = 0

    def ready_order(self, qty=2):
        self.n += 1
        order = sales.create_order(
            actor=self.owner, channel=self.amazon, customer=self.customer, channel_order_ref=f"402-{self.n}",
            items=[{"product": self.dino, "qty": qty}],
        )
        order = sales.confirm_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(order.status, "ready")
        return order


class ShipOrderServiceTests(ShipFixture, TestCase):
    def ship(self, order):
        return services.ship_order(actor=self.owner, order_id=order.pk, weight_g=380, dimensions_cm=[20, 15, 8])

    def test_ship_ready_order(self):
        order = self.ready_order(qty=2)
        shipment = self.ship(order)
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrder.Status.SHIPPED)
        self.assertEqual((shipment.status, shipment.carrier), ("created", "Fake Express"))
        self.assertTrue(shipment.awb and shipment.shipped_at)
        self.assertEqual(shipment.label_key, f"labels/{order.order_no}/{shipment.awb}.pdf")
        self.assertTrue(storage.read_bytes(shipment.label_key).startswith(b"%PDF"))
        item = order.items.get()
        self.assertEqual(item.unit_cost, self.lot.unit_cost)
        self.assertEqual(StockMovement.objects.filter(movement_type="ship_out", order_item=item).get().qty, 2)
        self.assertEqual(set(item.reservations.values_list("status", flat=True)), {StockReservation.Status.SHIPPED})
        self.lot.refresh_from_db()
        self.assertEqual((self.lot.on_hand, self.lot.reserved), (7, 0))
        self.assertEqual(find_mismatches(), [])

    @override_settings(SHIPPING_FAKE_FAIL=True)
    def test_carrier_failure_changes_nothing(self):
        order = self.ready_order()
        with self.assertRaises(DomainError) as ctx:
            self.ship(order)
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("carrier_unavailable", 502))
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")
        self.assertFalse(Shipment.objects.exists())
        self.assertFalse(StockMovement.objects.filter(movement_type="ship_out").exists())

    def test_not_ready_is_wrong_status(self):
        order = sales.create_order(
            actor=self.owner, channel=self.amazon, customer=self.customer, channel_order_ref="402-X",
            items=[{"product": self.dino, "qty": 1}],
        )
        with self.assertRaises(DomainError) as ctx:
            self.ship(order)
        self.assertEqual(ctx.exception.code, "wrong_status")

    def test_label_link_is_downloaded_and_stored(self):
        import io

        from apps.fulfilment.carriers import CreatedShipment

        order = self.ready_order()
        booked = CreatedShipment(carrier="Link Express", awb="LX 123/45", label_url="https://agg.example/l.pdf")
        with mock.patch("apps.fulfilment.carriers.create_shipment", return_value=booked), \
                mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"%PDF-link")) as urlopen:
            shipment = self.ship(order)
        urlopen.assert_called_once()
        self.assertEqual(shipment.label_key, f"labels/{order.order_no}/LX_123_45.pdf")  # AWB made key-safe
        self.assertEqual(storage.read_bytes(shipment.label_key), b"%PDF-link")

    def test_label_download_failure_is_502_and_awb_logged(self):
        from apps.fulfilment.carriers import CreatedShipment

        order = self.ready_order()
        booked = CreatedShipment(carrier="Link Express", awb="LX1", label_url="https://agg.example/l.pdf")
        with mock.patch("apps.fulfilment.carriers.create_shipment", return_value=booked), \
                mock.patch("urllib.request.urlopen", side_effect=OSError("timed out")):
            with self.assertLogs("apps.fulfilment", level="WARNING") as logs:
                with self.assertRaises(DomainError) as ctx:
                    self.ship(order)
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("label_unavailable", 502))
        self.assertEqual(ctx.exception.fields, {"awb": "LX1", "carrier": "Link Express"})
        self.assertTrue(any("cancel AWB LX1" in line for line in logs.output))
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")

    def test_second_ship_does_not_book_another_label(self):
        order = self.ready_order()
        self.ship(order)
        with mock.patch("apps.fulfilment.carriers.create_shipment") as book:
            with self.assertRaises(DomainError) as ctx:
                self.ship(order)
        self.assertEqual(ctx.exception.code, "wrong_status")
        book.assert_not_called()

    def test_every_booking_is_logged(self):
        order = self.ready_order()
        with self.assertLogs("apps.fulfilment", level="WARNING") as logs:
            shipment = self.ship(order)
        self.assertIn(f"booked AWB {shipment.awb}", logs.output[0])

    def test_db_failure_after_booking_logs_awb_and_rolls_back(self):
        order = self.ready_order()
        before = available_for(self.dino)
        with mock.patch("apps.inventory.services.ship_out", side_effect=RuntimeError("db down")):
            with self.assertLogs("apps.fulfilment", level="ERROR") as logs:
                with self.assertRaises(RuntimeError):
                    self.ship(order)
        self.assertIn("cancel AWB FAKE", logs.output[0])
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")
        self.assertFalse(Shipment.objects.exists())
        self.assertEqual(available_for(self.dino), before)


class ShipOrderApiTests(ShipFixture, APITestCase):
    def setUp(self):
        super().setUp()
        self.users = {r: make_user(r.lower(), r) for r in ("Production", "Packing", "Support")}
        self.users["Owner"] = self.owner
        self.body = {"weight_g": 380, "dimensions_cm": [20, 15, 8]}

    def post(self, role, order, body=None, **headers):
        self.client.force_authenticate(self.users[role])
        return self.client.post(f"/api/v1/orders/{order.pk}/ship/", body or self.body, format="json", **headers)

    def test_owner_and_packing_ship(self):
        for role in ("Owner", "Packing"):
            res = self.post(role, self.ready_order())
            self.assertEqual(res.status_code, 201, res.data)
            self.assertEqual(res.data["status"], "created")
            self.assertTrue(res.data["awb"].startswith("FAKE"))

    def test_support_and_production_refused(self):
        order = self.ready_order()
        for role in ("Support", "Production"):
            self.assertEqual(self.post(role, order).status_code, 403, role)

    def test_same_idempotency_key_ships_once(self):
        order = self.ready_order()
        first = self.post("Packing", order, HTTP_IDEMPOTENCY_KEY="ship-1")
        again = self.post("Packing", order, HTTP_IDEMPOTENCY_KEY="ship-1")
        self.assertEqual((first.status_code, again.status_code), (201, 201))
        self.assertEqual(first.data["awb"], again.data["awb"])
        self.assertEqual(Shipment.objects.count(), 1)

    @override_settings(SHIPPING_FAKE_FAIL=True)
    def test_carrier_failure_is_502_and_retry_with_same_key_works(self):
        order = self.ready_order()
        res = self.post("Packing", order, HTTP_IDEMPOTENCY_KEY="ship-2")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (502, "carrier_unavailable"))
        with override_settings(SHIPPING_FAKE_FAIL=False):
            self.assertEqual(self.post("Packing", order, HTTP_IDEMPOTENCY_KEY="ship-2").status_code, 201)

    def test_bad_body_is_400(self):
        order = self.ready_order()
        for body in ({"weight_g": 0, "dimensions_cm": [20, 15, 8]}, {"weight_g": 380, "dimensions_cm": [20, 15]}):
            res = self.post("Owner", order, body)
            self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
