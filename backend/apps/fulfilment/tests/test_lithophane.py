from decimal import Decimal

from django.test import TestCase

from apps.core.exceptions import DomainError
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.fulfilment.models import LithophaneUnit
from apps.inventory.models import StockMovement
from apps.inventory.services import find_mismatches
from apps.sales import services as sales
from apps.sales.models import Channel, Customer, SalesOrder


class LithophaneConfirmTests(TestCase):
    def setUp(self):
        self.owner = make_user()
        self.whatsapp = Channel.objects.get(code="whatsapp")
        self.customer = Customer.objects.create(name="Anu")
        self.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit", base_price=Decimal("899"))
        self.dino = make_product("DSK-001")
        finished_batch_lot(self.owner, self.dino, make_printer(), make_spool(), qty=9, good=9)

    def order(self, *lines):
        return sales.create_order(
            actor=self.owner, channel=self.whatsapp, customer=self.customer,
            items=[{"product": p, "qty": q} for p, q in lines],
        )

    def confirm(self, order):
        return sales.confirm_order(actor=self.owner, order_id=order.pk)

    def test_lithophane_item_makes_units_without_stock(self):
        order = self.confirm(self.order((self.litho, 2)))
        self.assertEqual(order.status, SalesOrder.Status.IN_PRODUCTION)
        units = LithophaneUnit.objects.order_by("unit_code")
        self.assertEqual(list(units.values_list("unit_code", "status")),
                         [("LP-0001", "awaiting_photo"), ("LP-0002", "awaiting_photo")])
        self.assertFalse(StockMovement.objects.filter(movement_type="reserve").exists())

    def test_codes_continue_after_the_highest(self):
        self.confirm(self.order((self.litho, 1)))
        LithophaneUnit.objects.filter(unit_code="LP-0001").update(unit_code="LP-0107")
        self.confirm(self.order((self.litho, 1)))
        self.assertTrue(LithophaneUnit.objects.filter(unit_code="LP-0108").exists())

    def test_mixed_order_reserves_batch_item_and_creates_units(self):
        order = self.confirm(self.order((self.dino, 2), (self.litho, 1)))
        self.assertEqual(order.status, SalesOrder.Status.IN_PRODUCTION)
        self.assertEqual(order.items.get(product=self.dino).reservations.get().qty, 2)
        self.assertEqual(order.items.get(product=self.litho).lithophane_units.count(), 1)
        self.assertEqual(find_mismatches(), [])

    def test_ready_when_every_unit_passed_qc(self):
        order = self.confirm(self.order((self.dino, 1), (self.litho, 2)))
        LithophaneUnit.objects.update(status="qc_done", approved_at=order.created_at)
        order.refresh_from_db()
        self.assertEqual(sales.refresh_order_status(order).status, SalesOrder.Status.READY)

    def test_not_ready_while_one_unit_is_missing(self):
        order = self.confirm(self.order((self.litho, 2)))
        unit = LithophaneUnit.objects.first()
        LithophaneUnit.objects.filter(pk=unit.pk).update(status="qc_done", approved_at=order.created_at)
        order.refresh_from_db()
        self.assertEqual(sales.refresh_order_status(order).status, SalesOrder.Status.IN_PRODUCTION)

    def test_cancel_refused_once_a_unit_is_printing(self):
        order = self.confirm(self.order((self.dino, 1), (self.litho, 1)))
        LithophaneUnit.objects.update(status="printing", approved_at=order.created_at)
        with self.assertRaises(DomainError) as ctx:
            sales.cancel_order(actor=self.owner, order_id=order.pk)
        self.assertEqual((ctx.exception.code, ctx.exception.fields), ("units_in_production", {"units": 1}))
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrder.Status.IN_PRODUCTION)

    def test_cancel_allowed_before_printing(self):
        order = self.confirm(self.order((self.dino, 1), (self.litho, 1)))
        self.assertEqual(sales.cancel_order(actor=self.owner, order_id=order.pk).status, "cancelled")
        self.assertEqual(find_mismatches(), [])
