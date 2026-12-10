"""Batches for confirmed orders, automatic or by hand (#373)."""
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog.models import Product
from apps.core import storage
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog, Setting
from apps.core.tests.factories import batches_by_hand, make_printer, make_product, make_spool, make_user, print_run
from apps.fulfilment import services as fulfilment
from apps.fulfilment.models import LithophaneUnit
from apps.honeycomb import services as honeycomb
from apps.honeycomb.models import FrameSize, HoneycombUnit
from apps.honeycomb.tests.test_checkout import CheckoutFixture
from apps.production import services
from apps.production.models import PrintBatch
from apps.sales import services as sales
from apps.sales.models import Channel, Customer


def automatic():
    Setting.objects.filter(key="production_batch_mode").delete()  # back to the default, `auto`


class OrderFixture:
    def setUp(self):
        super().setUp()
        self.owner = make_user("owner", "Owner")
        self.printer, self.spool = make_printer(), make_spool()
        self.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit")
        self.hc = Product.objects.create(sku="HC-TEST", name="Honeycomb test", category="honeycomb",
                                         tracking_level="unit")
        self.whatsapp = Channel.objects.get(code="whatsapp")
        self.customer = Customer.objects.create(name="Anu")

    def order(self, *items):
        order = sales.create_order(actor=self.owner, channel=self.whatsapp, customer=self.customer,
                                   items=[{"product": p, "qty": q} for p, q in items])
        return sales.confirm_order(actor=self.owner, order_id=order.pk)

    def litho_units(self, order):
        return list(LithophaneUnit.objects.filter(order_item__order=order).order_by("id"))

    def approve(self, unit):
        """The customer's OK on the preview, through the real service (the preview file is faked)."""
        LithophaneUnit.objects.filter(pk=unit.pk).update(status="preview_sent", preview_key="x/preview.png")
        with mock.patch.object(storage, "exists", return_value=True):
            return fulfilment.approve_unit(actor=self.owner, unit_id=unit.pk)


class AutoBatchTests(OrderFixture, TestCase):
    def test_an_approved_lithophane_goes_on_a_plate_and_the_next_joins_it(self):
        order = self.order((self.litho, 2))
        first, second = self.litho_units(order)
        self.assertFalse(PrintBatch.objects.exists())  # waiting for photos: nothing to print yet
        self.approve(first)
        batch = PrintBatch.objects.get()
        self.assertEqual((batch.status, batch.qty_planned, batch.product_id), ("planned", 1, self.litho.pk))
        self.approve(second)
        batch.refresh_from_db()
        self.assertEqual(PrintBatch.objects.count(), 1)
        self.assertEqual(batch.qty_planned, 2)
        self.assertEqual(sorted(batch.lithophane_units.values_list("pk", flat=True)), [first.pk, second.pk])
        self.assertTrue(AuditLog.objects.filter(table_name="production_printbatch", actor=None).exists())

    def test_built_honeycomb_pieces_get_a_batch_at_confirm(self):
        with mock.patch.object(honeycomb, "create_units", side_effect=self._built_units):
            hc2 = Product.objects.create(sku="HC-TWO", name="Honeycomb two", category="honeycomb",
                                         tracking_level="unit")
            order = self.order((self.hc, 2), (hc2, 1))
        batches = list(PrintBatch.objects.order_by("id"))
        self.assertEqual(len(batches), 2)  # one per item
        self.assertEqual([b.qty_planned for b in batches], [2, 1])
        self.assertEqual(HoneycombUnit.objects.filter(order_item__order=order, batch__isnull=True).count(), 0)

    def _built_units(self, *, actor, order_item):
        return [HoneycombUnit.objects.create(order_item=order_item, unit_code=f"HC-T{order_item.pk}-{i}",
                                             status="built") for i in range(order_item.qty)]

    def test_manual_mode_makes_no_batch(self):
        batches_by_hand()
        order = self.order((self.litho, 1))
        self.approve(self.litho_units(order)[0])
        self.assertFalse(PrintBatch.objects.exists())

    def test_a_plate_with_a_run_is_not_joined(self):
        order = self.order((self.litho, 2))
        first, second = self.litho_units(order)
        self.approve(first)
        batch = PrintBatch.objects.get()
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk)
        services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=self.printer.pk)
        self.approve(second)
        self.assertEqual(PrintBatch.objects.count(), 2)
        second.refresh_from_db()
        self.assertNotEqual(second.batch_id, batch.pk)

    def test_a_rejected_unit_goes_on_a_new_plate(self):
        order = self.order((self.litho, 2))
        first, second = self.litho_units(order)
        self.approve(first)
        self.approve(second)
        batch = PrintBatch.objects.get()
        print_run(self.owner, batch, self.printer, self.spool, hours=1, grams="20")
        services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[second.pk])
        second.refresh_from_db()
        self.assertEqual(second.status, "rejected")
        again = PrintBatch.objects.exclude(pk=batch.pk).get()
        self.assertEqual((again.status, again.qty_planned, second.batch_id), ("planned", 1, again.pk))
        # the closed batch keeps its QC: the reject is still its waste
        batch.refresh_from_db()
        part = services.batch_summary(batch)["parts"][0]
        self.assertEqual((part["good"], part["rejected"]), (1, 1))
        self.assertGreater(Decimal(services.batch_costing(batch)["waste"]), 0)

    def test_a_unit_taken_out_stays_out(self):
        order = self.order((self.litho, 3))
        a, b, c = self.litho_units(order)
        self.approve(a)
        self.approve(b)
        batch = PrintBatch.objects.get()
        services.remove_unit_from_batch(actor=self.owner, batch_id=batch.pk, unit_id=a.pk)
        self.approve(c)
        a.refresh_from_db()
        batch.refresh_from_db()
        self.assertIsNone(a.batch_id)
        self.assertEqual(batch.qty_planned, 2)

    def test_cancelling_the_order_takes_its_units_off_planned_plates(self):
        order = self.order((self.litho, 2))
        first, second = self.litho_units(order)
        self.approve(first)
        self.approve(second)
        batch = PrintBatch.objects.get()
        sales.cancel_order(actor=self.owner, order_id=order.pk)
        batch.refresh_from_db()
        first.refresh_from_db()
        self.assertEqual((batch.status, first.batch_id), ("cancelled", None))

    def test_an_order_on_a_printing_plate_still_cannot_be_cancelled(self):
        order = self.order((self.litho, 1))
        self.approve(self.litho_units(order)[0])
        batch = PrintBatch.objects.get()
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk)
        services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=self.printer.pk)
        with self.assertRaises(DomainError) as ctx:
            sales.cancel_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(ctx.exception.code, "units_in_production")

    def test_a_refusal_after_writing_rolls_back_and_the_confirm_goes_on(self):
        real = services.plan_batch

        def plan_then_refuse(**kw):
            real(**kw)  # the batch and the unit links are written, then refused
            raise DomainError("boom", "Refused late")

        with mock.patch.object(honeycomb, "create_units", side_effect=self._built_units), \
                mock.patch.object(services, "plan_batch", side_effect=plan_then_refuse):
            order = self.order((self.hc, 2))
        order.refresh_from_db()
        self.assertIn(order.status, ("confirmed", "in_production"))  # confirmed all the same
        self.assertFalse(PrintBatch.objects.exists())
        self.assertFalse(HoneycombUnit.objects.filter(order_item__order=order, batch__isnull=False).exists())
        self.assertTrue(AuditLog.objects.filter(table_name="sales_orderitem", after_json__code="boom").exists())

    def test_a_refusal_is_audited_and_never_breaks_the_confirm(self):
        order = self.order((self.litho, 1))
        unit = self.litho_units(order)[0]
        with mock.patch.object(services, "plan_batch", side_effect=DomainError("boom", "Refused")):
            self.approve(unit)
        unit.refresh_from_db()
        self.assertEqual((unit.status, unit.batch_id), ("approved", None))
        row = AuditLog.objects.get(table_name="sales_orderitem", row_id=str(unit.order_item_id))
        self.assertEqual(row.after_json["auto_batch"], "skipped")
        self.assertEqual(row.after_json["code"], "boom")

    def test_stock_items_get_no_batch(self):
        dino = make_product("DSK-1")
        from apps.core.tests.factories import finished_batch_lot

        finished_batch_lot(self.owner, dino, self.printer, self.spool, qty=3, good=3)
        before = PrintBatch.objects.count()
        self.order((dino, 1))
        self.assertEqual(PrintBatch.objects.count(), before)


@mock.patch("apps.store.tasks.send_order_received.delay")
@mock.patch("apps.store.tasks.send_order_confirmation.delay")
class WebOrderAutoBatchTests(CheckoutFixture):
    def setUp(self):
        super().setUp()
        automatic()  # the fixture plans by hand; this is the default

    def pay(self):
        with self.captureOnCommitCallbacks(execute=True):
            placed = self.client.post("/api/v1/store/orders/", self.body(), format="json").data
        from apps.sales.models import SalesOrder

        order = SalesOrder.objects.get(order_no=placed["order_no"])
        with self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=make_user(), order_id=order.pk, method="cash")
        return HoneycombUnit.objects.get()

    def test_a_paid_web_honeycomb_order_has_its_batch(self, *_):
        unit = self.pay()
        self.assertEqual(unit.status, "built")
        self.assertIsNotNone(unit.batch_id)
        self.assertEqual((unit.batch.status, unit.batch.qty_planned), ("planned", 1))
        # nothing printed yet: the piece can still be rebuilt (the plate takes the new files)
        self.assertEqual(honeycomb.start_rebuild(actor=make_user("o2"), unit_id=unit.pk).pk, unit.pk)

    def test_a_built_piece_goes_on_a_plate(self, *_):
        batches_by_hand()
        unit = self.pay()
        self.assertIsNone(unit.batch_id)
        automatic()
        storage.put_bytes(unit.prepared_key, honeycomb.REFERENCE.read_bytes(), "image/png")
        small = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        HoneycombUnit.objects.filter(pk=unit.pk).update(status="awaiting_build", frame_spec=small.spec())
        self.assertEqual(honeycomb.run_build_unit(unit.pk), "built")
        unit.refresh_from_db()
        self.assertEqual((unit.status, unit.batch.status), ("built", "planned"))


class AddRemoveUnitsTests(OrderFixture, TestCase):
    def setUp(self):
        super().setUp()
        batches_by_hand()

    def ready(self, qty=1):
        units = self.litho_units(self.order((self.litho, qty)))
        LithophaneUnit.objects.filter(pk__in=[u.pk for u in units]).update(status="approved",
                                                                            approved_at=timezone.now())
        return units

    def test_add_and_take_out(self):
        a, b = self.ready(2)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[a.pk])
        batch = services.add_units_to_batch(actor=self.owner, batch_id=batch.pk, unit_ids=[b.pk])
        self.assertEqual(batch.qty_planned, 2)
        batch = services.remove_unit_from_batch(actor=self.owner, batch_id=batch.pk, unit_id=a.pk)
        a.refresh_from_db()
        self.assertEqual((batch.qty_planned, a.batch_id, a.status), (1, None, "approved"))
        self.refused("last_unit", services.remove_unit_from_batch, batch_id=batch.pk, unit_id=b.pk)  # cancel it

    def test_no_units_onto_an_inactive_product(self):
        a, b = self.ready(2)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[a.pk])
        Product.objects.filter(pk=self.litho.pk).update(active=False)
        self.refused("product_inactive", services.add_units_to_batch, batch_id=batch.pk, unit_ids=[b.pk])

    def refused(self, code, fn, **kw):
        with self.assertRaises(DomainError) as ctx:
            fn(actor=self.owner, **kw)
        self.assertEqual(ctx.exception.code, code)

    def test_the_planning_rules_hold(self):
        a, b = self.ready(2)
        (other,) = self.ready(1)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[a.pk])
        second = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[other.pk])
        self.refused("unit_in_other_batch", services.add_units_to_batch, batch_id=batch.pk, unit_ids=[other.pk])
        self.refused("duplicate_unit", services.add_units_to_batch, batch_id=batch.pk, unit_ids=[b.pk, b.pk])
        self.refused("unit_not_in_batch", services.remove_unit_from_batch, batch_id=batch.pk, unit_id=other.pk)
        print_run(self.owner, second, self.printer, self.spool, hours=1, grams="10")
        self.refused("wrong_status", services.add_units_to_batch, batch_id=second.pk, unit_ids=[b.pk])
        dino = services.plan_batch(actor=self.owner, product=make_product("DSK-1"), qty_planned=3)
        self.refused("units_not_allowed", services.add_units_to_batch, batch_id=dino.pk, unit_ids=[b.pk])

    def test_a_plate_with_a_cancelled_run_is_locked(self):
        a, b = self.ready(2)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[a.pk])
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=self.printer.pk)
        services.cancel_run(actor=self.owner, run_id=run.pk)
        self.refused("has_runs", services.add_units_to_batch, batch_id=batch.pk, unit_ids=[b.pk])


class BatchUnitsApiTests(OrderFixture, APITestCase):
    def setUp(self):
        super().setUp()
        batches_by_hand()
        units = self.litho_units(self.order((self.litho, 2)))
        LithophaneUnit.objects.filter(pk__in=[u.pk for u in units]).update(status="approved",
                                                                            approved_at=timezone.now())
        self.a, self.b = units
        self.batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[self.a.pk])

    def test_add_and_remove(self):
        self.client.force_authenticate(make_user("maker", "Production"))
        url = f"/api/v1/batches/{self.batch.pk}/units/"
        res = self.client.post(url, {"units": [self.b.pk]}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["qty_planned"], 2)
        self.assertEqual(sorted(res.data["lithophane_units"]), sorted([self.a.unit_code, self.b.unit_code]))
        res = self.client.delete(f"{url}{self.a.pk}/")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["lithophane_units"], [self.b.unit_code])

    def test_errors_and_roles(self):
        url = f"/api/v1/batches/{self.batch.pk}/units/"
        self.client.force_authenticate(make_user("maker", "Production"))
        res = self.client.post(url, {"units": []}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        res = self.client.post(url, {"units": [self.a.pk]}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "unit_in_other_batch"))
        self.client.force_authenticate(make_user("packer", "Packing"))
        self.assertEqual(self.client.post(url, {"units": [self.b.pk]}, format="json").status_code, 403)
        self.assertEqual(self.client.delete(f"{url}{self.a.pk}/").status_code, 403)
