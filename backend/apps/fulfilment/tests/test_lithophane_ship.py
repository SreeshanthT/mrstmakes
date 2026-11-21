import tempfile
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core import storage
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.fulfilment import services as fulfilment
from apps.fulfilment.models import LithophaneUnit
from apps.inventory.models import StockMovement
from apps.inventory.services import find_mismatches
from apps.production import services as production
from apps.sales import services as sales
from apps.sales.models import Channel, Customer


class ShipLithophaneTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        self.owner = make_user()
        self.printer, self.spool = make_printer(), make_spool(grams=5000)
        self.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit")
        self.whatsapp = Channel.objects.get(code="whatsapp")
        self.customer = Customer.objects.create(name="Anu")

    def order(self, *lines):
        order = sales.create_order(actor=self.owner, channel=self.whatsapp, customer=self.customer,
                                   items=[{"product": p, "qty": q} for p, q in lines])
        return sales.confirm_order(actor=self.owner, order_id=order.pk)

    def approve(self, unit):
        """The customer flow from #18: photo with consent, preview, OK."""
        fulfilment.record_photo(actor=self.owner, unit_id=unit.pk, consent_at=timezone.now() - timedelta(hours=1),
                                content_type="image/jpeg")
        unit.refresh_from_db()
        storage.put_bytes(unit.photo_key, b"PHOTO", "image/jpeg")
        fulfilment.record_preview(actor=self.owner, unit_id=unit.pk, content_type="image/png")
        unit.refresh_from_db()
        storage.put_bytes(unit.preview_key, b"PREVIEW", "image/png")
        fulfilment.approve_unit(actor=self.owner, unit_id=unit.pk)

    def print_and_pass(self, units, grams):
        batch = production.plan_batch(actor=self.owner, printer=self.printer, product=self.litho,
                                      lithophane_units=[u.pk for u in units])
        batch = production.start_batch(actor=self.owner, batch_id=batch.pk)
        production.finish_batch(actor=self.owner, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=2),
                                spools=[{"spool": self.spool, "grams_used": Decimal(grams)}])
        batch, _ = production.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[])
        return batch

    def ship(self, order):
        return fulfilment.ship_order(actor=self.owner, order_id=order.pk, weight_g=300, dimensions_cm=[25, 20, 5])

    def test_lithophane_order_from_confirm_to_ship(self):
        order = self.order((self.litho, 1))
        unit = LithophaneUnit.objects.get()
        self.approve(unit)
        batch = self.print_and_pass([unit], "90")
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")

        shipment = self.ship(order)
        order.refresh_from_db()
        self.assertEqual((order.status, shipment.status), ("shipped", "created"))
        self.assertFalse(StockMovement.objects.exists())
        self.assertEqual(order.items.get().unit_cost, production.cost_per_good_unit(batch))
        self.assertEqual(order.items.get().unit_cost, Decimal("82.60"))  # 81.00 PLA + 1.60 power, 1 good unit

    def test_units_from_two_batches_are_averaged(self):
        order = self.order((self.litho, 2))
        first, second = LithophaneUnit.objects.order_by("id")
        for unit in (first, second):
            self.approve(unit)
        cheap = self.print_and_pass([first], "45")   # 40.50 + 1.60 = 42.10
        dear = self.print_and_pass([second], "90")   # 81.00 + 1.60 = 82.60
        self.ship(order)
        expected = ((production.cost_per_good_unit(cheap) + production.cost_per_good_unit(dear)) / 2).quantize(
            Decimal("0.01"))
        self.assertEqual(order.items.get().unit_cost, expected)
        self.assertEqual(expected, Decimal("62.35"))

    def test_mixed_order_deducts_only_the_batch_item(self):
        dino = make_product("DSK-001")
        _, lot = finished_batch_lot(self.owner, dino, make_printer("A1-02"), self.spool, qty=3, good=3)
        order = self.order((dino, 2), (self.litho, 1))
        unit = LithophaneUnit.objects.get()
        self.approve(unit)
        self.print_and_pass([unit], "90")
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")

        self.ship(order)
        ship_outs = StockMovement.objects.filter(movement_type="ship_out")
        self.assertEqual(list(ship_outs.values_list("order_item__product__sku", "qty")), [("DSK-001", 2)])
        costs = dict(order.items.values_list("product__sku", "unit_cost"))
        self.assertEqual(costs, {"DSK-001": lot.unit_cost, "LTH-A5": Decimal("82.60")})
        self.assertEqual(find_mismatches(), [])
