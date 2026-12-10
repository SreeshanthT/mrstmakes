"""Honeycomb units in print batches (#372): planned, printed and checked unit by unit like lithophanes."""
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.catalog.models import Product
from apps.core.exceptions import DomainError
from apps.core.tests.factories import batches_by_hand, make_printer, make_product, make_spool, make_user, print_run
from apps.honeycomb import services as honeycomb
from apps.honeycomb.models import HoneycombUnit
from apps.production import services
from apps.production.models import PrintBatch, PrintRun
from apps.sales import services as sales
from apps.sales.models import Channel, Customer, SalesOrder


class HoneycombBatchFixture:
    def setUp(self):
        super().setUp()
        batches_by_hand()  # these tests plan the plates themselves
        self.owner = make_user("owner", "Owner")
        self.printer, self.spool = make_printer(), make_spool()
        self.hc = Product.objects.create(sku="HC-TEST", name="Honeycomb test", category="honeycomb",
                                         tracking_level="unit")
        self.other_hc = Product.objects.create(sku="HC-OTHER", name="Honeycomb other", category="honeycomb",
                                               tracking_level="unit")
        self.whatsapp = Channel.objects.get(code="whatsapp")
        self.customer = Customer.objects.create(name="Anu")

    def units(self, qty=2, product=None, built=True):
        order = sales.create_order(actor=self.owner, channel=self.whatsapp, customer=self.customer,
                                   items=[{"product": product or self.hc, "qty": qty}])
        order = sales.confirm_order(actor=self.owner, order_id=order.pk)
        units = list(HoneycombUnit.objects.filter(order_item__order=order).order_by("id"))
        if built:
            HoneycombUnit.objects.filter(pk__in=[u.pk for u in units]).update(status="built")
        for u in units:
            u.refresh_from_db()
        return order, units

    def plan(self, units, product=None, **kw):
        return services.plan_batch(actor=self.owner, product=product or self.hc,
                                   honeycomb_units=[u.pk for u in units], **kw)

    def printed(self, units):
        batch = self.plan(units)
        print_run(self.owner, batch, self.printer, self.spool, hours=1, grams="40")
        return batch

    def status(self, unit):
        unit.refresh_from_db()
        return unit.status


class PlanHoneycombBatchTests(HoneycombBatchFixture, TestCase):
    def assert_refused(self, code, **kw):
        with self.assertRaises(DomainError) as ctx:
            services.plan_batch(actor=self.owner, product=kw.pop("product", self.hc), **kw)
        self.assertEqual(ctx.exception.code, code)

    def test_plans_built_units(self):
        _, units = self.units(2)
        batch = self.plan(units)
        self.assertEqual(batch.qty_planned, 2)
        self.assertEqual(sorted(batch.honeycomb_units.values_list("pk", flat=True)), [u.pk for u in units])
        self.assertEqual({self.status(u) for u in units}, {"built"})

    def test_refuses_units_not_built_yet(self):
        _, units = self.units(1, built=False)
        self.assert_refused("unit_not_ready", honeycomb_units=[units[0].pk])

    def test_refuses_lithophane_field_and_missing_units(self):
        _, units = self.units(1)
        self.assert_refused("units_not_allowed", lithophane_units=[units[0].pk])
        self.assert_refused("units_required")
        self.assert_refused("unit_not_found", honeycomb_units=[999999])

    def test_refuses_another_product_and_an_open_batch(self):
        _, units = self.units(1)
        self.assert_refused("unit_product_mismatch", product=self.other_hc, honeycomb_units=[units[0].pk])
        self.plan(units)
        self.assert_refused("unit_in_other_batch", honeycomb_units=[units[0].pk])

    def test_stock_product_takes_no_honeycomb_units(self):
        _, units = self.units(1)
        self.assert_refused("units_not_allowed", product=make_product("DSK-1"), qty_planned=1,
                            honeycomb_units=[units[0].pk])


class PrintHoneycombBatchTests(HoneycombBatchFixture, TestCase):
    def test_start_run_prints_the_units_and_cancel_run_puts_them_back(self):
        _, units = self.units(2)
        batch = self.plan(units)
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=self.printer.pk)
        self.assertEqual({self.status(u) for u in units}, {"printing"})
        services.cancel_run(actor=self.owner, run_id=run.pk)
        self.assertEqual({self.status(u) for u in units}, {"built"})
        batch.refresh_from_db()
        self.assertEqual(batch.status, "planned")
        self.assertEqual(units[0].batch_id, batch.pk)

    def test_cancel_batch_releases_the_units(self):
        _, units = self.units(2)
        batch = self.plan(units)
        services.cancel_batch(actor=self.owner, batch_id=batch.pk)
        for u in units:
            u.refresh_from_db()
            self.assertEqual((u.status, u.batch_id), ("built", None))

    def test_finish_counts_the_units_on_the_plate(self):
        _, units = self.units(3)
        batch = self.printed(units)
        run = batch.runs.get()
        self.assertEqual(run.status, PrintRun.Status.PRINTED)
        self.assertEqual(run.lines.get().qty_printed, 3)

    def test_qc_passes_good_units_and_makes_the_order_ready(self):
        order, units = self.units(2)
        batch = self.printed(units)
        services.qc_batch(actor=self.owner, batch_id=batch.pk)
        batch.refresh_from_db()
        self.assertEqual((batch.status, batch.qty_good, batch.qty_rejected), ("closed", 2, 0))
        self.assertEqual({self.status(u) for u in units}, {"done"})
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrder.Status.READY)
        from apps.fulfilment.services import unit_item_cost

        self.assertGreater(unit_item_cost(units[0].order_item), 0)  # the item's cost comes from its batch

    def test_qc_reject_sends_the_unit_back_to_be_reprinted(self):
        order, units = self.units(2)
        batch = self.printed(units)
        services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[units[1].pk])
        self.assertEqual([self.status(u) for u in units], ["done", "built"])
        order.refresh_from_db()
        self.assertNotEqual(order.status, SalesOrder.Status.READY)
        summary = services.batch_summary(PrintBatch.objects.get(pk=batch.pk))["parts"][0]
        self.assertEqual((summary["good"], summary["rejected"], summary["awaiting_qc"]), (1, 1, 0))
        # back in the queue: a new plate takes it
        self.assertEqual(list(services.plannable_units(self.hc.pk, services.HONEYCOMB)), [units[1]])
        again = self.plan([units[1]])
        self.assertEqual(again.qty_planned, 1)

    def test_a_piece_on_several_plates_counts_once(self):
        _, units = self.units(2)
        batch = self.printed(units)  # top panels
        print_run(self.owner, batch, self.printer, self.spool, hours=1, grams="30")  # bottom panels
        lines = list(batch.runs.order_by("id").values_list("lines__qty_printed", flat=True))
        self.assertEqual(lines, [2, 0])
        self.assertEqual(services.batch_summary(batch)["parts"][0]["printed"], 2)
        services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[units[0].pk])
        batch.refresh_from_db()
        self.assertEqual((batch.qty_good, batch.qty_rejected), (1, 1))
        from apps.fulfilment.services import unit_item_cost
        from apps.production.services import batch_cost

        self.assertEqual(unit_item_cost(units[1].order_item), batch_cost(batch))  # both plates on the one good piece

    def test_failed_plate_does_not_use_up_the_count(self):
        _, units = self.units(1)
        batch = self.plan(units)
        print_run(self.owner, batch, self.printer, self.spool, hours=1, grams="10", outcome="failed")
        print_run(self.owner, batch, self.printer, self.spool, hours=1, grams="30")
        self.assertEqual(list(batch.runs.order_by("id").values_list("lines__qty_printed", flat=True)), [1, 1])

    def test_rebuild_refused_once_the_plate_prints(self):
        _, units = self.units(1)
        batch = self.plan(units)
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=self.printer.pk)
        services.cancel_run(actor=self.owner, run_id=run.pk)  # planned again, but a run was on it
        with self.assertRaises(DomainError) as ctx:
            honeycomb.start_rebuild(actor=self.owner, unit_id=units[0].pk)
        self.assertEqual(ctx.exception.code, "unit_in_batch")

    def test_a_rejected_piece_waits_for_a_new_plate(self):
        _, units = self.units(1)
        batch = self.printed(units)
        services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[units[0].pk])
        with self.assertRaises(DomainError) as ctx:
            honeycomb.set_unit_status(actor=self.owner, unit_id=units[0].pk, status="printing")
        self.assertEqual(ctx.exception.code, "unit_in_batch")

    def test_summary_while_printing(self):
        _, units = self.units(2)
        batch = self.printed(units)
        part = services.batch_summary(batch)["parts"][0]
        self.assertEqual((part["good"], part["rejected"], part["awaiting_qc"]), (0, 0, 2))

    def test_unit_status_buttons_refused_while_in_a_batch(self):
        _, units = self.units(1)
        self.plan(units)
        with self.assertRaises(DomainError) as ctx:
            honeycomb.set_unit_status(actor=self.owner, unit_id=units[0].pk, status="printing")
        self.assertEqual(ctx.exception.code, "unit_in_batch")

    def test_order_on_a_plate_that_printed_cannot_be_cancelled(self):
        order, units = self.units(1)
        batch = self.plan(units)
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=self.printer.pk)
        services.cancel_run(actor=self.owner, run_id=run.pk)  # planned again, with a run on it
        with self.assertRaises(DomainError) as ctx:
            sales.cancel_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(ctx.exception.code, "units_in_production")
        self.assertEqual(self.status(units[0]), "built")

    def test_cancelling_the_order_frees_a_plate_that_printed_nothing(self):
        order, units = self.units(1)
        batch = self.plan(units)
        sales.cancel_order(actor=self.owner, order_id=order.pk)
        batch.refresh_from_db()
        self.assertEqual((batch.status, self.status(units[0])), ("cancelled", "cancelled"))


class HoneycombBatchApiTests(HoneycombBatchFixture, APITestCase):
    def test_create_and_show_a_honeycomb_batch(self):
        _, units = self.units(2)
        self.client.force_authenticate(self.owner)
        res = self.client.post("/api/v1/batches/", {"product": self.hc.pk, "honeycomb_units": [u.pk for u in units]},
                               format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["honeycomb_units"], sorted(u.unit_code for u in units))
        self.assertEqual(res.data["lithophane_units"], [])
        rows = self.client.get("/api/v1/honeycomb/units/", {"batch": res.data["id"]}).data["results"]
        self.assertEqual(sorted(r["id"] for r in rows), [u.pk for u in units])
        self.assertEqual(rows[0]["batch"]["batch_no"], res.data["batch_no"])
        self.assertEqual(rows[0]["product"], self.hc.pk)

    def test_plannable_filter(self):
        _, ready = self.units(2)
        _, waiting = self.units(1, built=False)
        _, planned = self.units(1)
        self.plan(planned)
        self.client.force_authenticate(make_user("maker", "Production"))
        res = self.client.get("/api/v1/honeycomb/units/", {"plannable_for": self.hc.pk})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(sorted(r["id"] for r in res.data["results"]), [u.pk for u in ready])
        self.assertEqual(self.client.get("/api/v1/honeycomb/units/", {"plannable_for": "x"}).data["count"], 0)

    def test_status_endpoint_refuses_a_batched_unit(self):
        _, units = self.units(1)
        self.plan(units)
        self.client.force_authenticate(self.owner)
        res = self.client.post(f"/api/v1/honeycomb/units/{units[0].pk}/status/", {"status": "printing"},
                               format="json")
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.data["error"]["code"], "unit_in_batch")
