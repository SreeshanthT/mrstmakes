from datetime import timedelta

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.exceptions import DomainError
from apps.core.tests.factories import batches_by_hand, make_printer, make_product, make_spool, make_user, print_run
from apps.fulfilment.models import LithophaneUnit
from apps.production import services
from apps.production.models import PrintBatch
from apps.sales import services as sales
from apps.sales.models import Channel, Customer


class LithophaneBatchFixture:
    def setUp(self):
        super().setUp()
        batches_by_hand()  # these tests plan the plates themselves
        self.owner = make_user("owner", "Owner")
        self.printer, self.spool = make_printer(), make_spool()
        self.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit")
        self.other_litho = make_product("LTH-A4", name="Lithophane A4", tracking_level="unit")
        self.whatsapp = Channel.objects.get(code="whatsapp")
        self.customer = Customer.objects.create(name="Anu")

    def units(self, qty=2, product=None, approved=True):
        order = sales.create_order(
            actor=self.owner, channel=self.whatsapp, customer=self.customer,
            items=[{"product": product or self.litho, "qty": qty}],
        )
        order = sales.confirm_order(actor=self.owner, order_id=order.pk)
        units = list(LithophaneUnit.objects.filter(order_item__order=order).order_by("id"))
        if approved:
            LithophaneUnit.objects.filter(pk__in=[u.pk for u in units]).update(
                status="approved", approved_at=timezone.now()
            )
        for u in units:
            u.refresh_from_db()
        return order, units

    def plan(self, units, product=None, **kw):
        return services.plan_batch(actor=self.owner, product=product or self.litho,
                                   lithophane_units=[u.pk for u in units], **kw)

    def printed(self, units, printer=None):
        """A batch of these units with one printed run on it: ready for its unit QC."""
        batch = self.plan(units)
        print_run(self.owner, batch, printer or self.printer, self.spool, hours=1, grams="20")
        return batch

    def codes(self, status):
        return sorted(LithophaneUnit.objects.filter(status=status).values_list("unit_code", flat=True))


class PlanLithophaneBatchTests(LithophaneBatchFixture, TestCase):
    def assert_refused(self, code, units, **kw):
        with self.assertRaises(DomainError) as ctx:
            self.plan(units, **kw)
        self.assertEqual(ctx.exception.code, code)
        self.assertFalse(PrintBatch.objects.exists())

    def test_approved_units_are_linked(self):
        _, units = self.units(2)
        batch = self.plan(units)
        self.assertEqual(batch.qty_planned, 2)
        self.assertEqual(sorted(batch.lithophane_units.values_list("pk", flat=True)), [u.pk for u in units])

    def test_unapproved_unit_refused(self):
        _, units = self.units(1, approved=False)
        self.assert_refused("lithophane_not_approved", units)

    def test_unit_in_another_open_batch_refused(self):
        _, units = self.units(2)
        self.plan(units[:1])
        with self.assertRaises(DomainError) as ctx:
            self.plan(units)
        self.assertEqual(ctx.exception.code, "unit_in_other_batch")
        self.assertEqual(PrintBatch.objects.count(), 1)

    def test_other_product_refused(self):
        _, units = self.units(1, product=self.other_litho)
        self.assert_refused("unit_product_mismatch", units)

    def test_cancelled_order_refused(self):
        order, units = self.units(1)
        sales.cancel_order(actor=self.owner, order_id=order.pk)
        self.assert_refused("order_not_active", units)

    def test_qty_must_match_units(self):
        _, units = self.units(2)
        self.assert_refused("qty_mismatch", units, qty_planned=3)

    def test_units_required_for_unit_product_and_refused_for_batch_product(self):
        with self.assertRaises(DomainError) as ctx:
            services.plan_batch(actor=self.owner, product=self.litho, qty_planned=2)
        self.assertEqual(ctx.exception.code, "units_required")
        _, units = self.units(1)
        dino = make_product("DSK-001")
        self.assert_refused("units_not_allowed", units, product=dino)

    def test_rejected_unit_can_be_reprinted_after_its_batch_is_done(self):
        _, units = self.units(1)
        old = self.plan(units)
        PrintBatch.objects.filter(pk=old.pk).update(status="closed")
        LithophaneUnit.objects.filter(pk=units[0].pk).update(status="rejected")
        again = self.plan(units)
        units[0].refresh_from_db()
        self.assertEqual(units[0].batch_id, again.pk)


class StartCancelLithophaneBatchTests(LithophaneBatchFixture, TestCase):
    def start(self, batch):
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk)
        return services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=self.printer.pk)

    def test_start_moves_units_to_printing_and_cancel_restores_them(self):
        _, units = self.units(2)
        batch = self.plan(units)
        run = self.start(batch)
        self.assertEqual(self.codes("printing"), ["LP-0001", "LP-0002"])
        services.cancel_run(actor=self.owner, run_id=run.pk)  # nothing printed: the batch can be cancelled
        services.cancel_batch(actor=self.owner, batch_id=batch.pk)
        self.assertEqual(self.codes("approved"), ["LP-0001", "LP-0002"])
        self.assertFalse(LithophaneUnit.objects.filter(batch__isnull=False).exists())
        # back in the queue: they can go on a new plate
        self.assertEqual(self.plan(units).qty_planned, 2)

    def test_order_on_a_plate_cannot_be_cancelled_and_start_rechecks(self):
        order, units = self.units(1)
        batch = self.plan(units)
        services.cancel_run(actor=self.owner, run_id=self.start(batch).pk)  # a plate that began printing
        with self.assertRaises(DomainError) as ctx:
            sales.cancel_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(ctx.exception.code, "units_in_production")
        # if the order is cancelled some other way, start still refuses to print it
        order.__class__.objects.filter(pk=order.pk).update(status="cancelled")
        with self.assertRaises(DomainError) as ctx:
            self.start(batch)
        self.assertEqual(ctx.exception.code, "order_not_active")
        self.assertEqual(self.codes("approved"), ["LP-0001"])
        # cancelling the batch frees the order to be cancelled
        services.cancel_batch(actor=self.owner, batch_id=batch.pk)
        order.__class__.objects.filter(pk=order.pk).update(status="in_production")
        self.assertEqual(sales.cancel_order(actor=self.owner, order_id=order.pk).status, "cancelled")

    def test_close_refused_for_lithophane_batch(self):
        _, units = self.units(1)
        batch = self.printed(units)
        with self.assertRaises(DomainError) as ctx:
            services.close_batch(actor=self.owner, batch_id=batch.pk)
        self.assertEqual(ctx.exception.code, "unit_qc_required")
        from apps.inventory.models import StockLot

        self.assertFalse(StockLot.objects.filter(product=self.litho).exists())

    def test_cancel_planned_batch_unlinks_units(self):
        _, units = self.units(1)
        batch = self.plan(units)
        services.cancel_batch(actor=self.owner, batch_id=batch.pk)
        units[0].refresh_from_db()
        self.assertEqual((units[0].status, units[0].batch_id), ("approved", None))

    def test_finish_keeps_units_printing(self):
        _, units = self.units(1)
        self.printed(units)
        self.assertEqual(self.codes("printing"), ["LP-0001"])


class LithophaneBatchApiTests(LithophaneBatchFixture, APITestCase):
    def test_batch_list_query_count_does_not_grow_with_batches(self):
        self.client.force_authenticate(self.owner)
        _, units = self.units(1)
        self.plan(units)
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.client.get("/api/v1/batches/")  # warm-up: the user's permissions are cached on it after the first request
        with CaptureQueriesContext(connection) as first:
            self.client.get("/api/v1/batches/")
        for _ in range(3):
            _, more = self.units(1)
            self.plan(more)
        with self.assertNumQueries(len(first.captured_queries)):
            self.client.get("/api/v1/batches/")

    def test_post_batches_with_units(self):
        _, units = self.units(2)
        self.client.force_authenticate(self.owner)
        res = self.client.post("/api/v1/batches/", {
            "product": self.litho.pk, "lithophane_units": [u.pk for u in units],
        }, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["qty_planned"], res.data["lithophane_units"]), (2, ["LP-0001", "LP-0002"]))
        res = self.client.post("/api/v1/batches/", {
            "product": self.litho.pk, "lithophane_units": [units[0].pk],
        }, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "unit_in_other_batch"))
        res = self.client.post("/api/v1/batches/", {
            "product": self.litho.pk, "lithophane_units": [999999],
        }, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "unit_not_found"))


class LithophaneQcTests(LithophaneBatchFixture, APITestCase):
    def status_of(self, order):
        order.refresh_from_db()
        return order.status

    def test_one_rejected_unit_no_stock_then_reprint_makes_order_ready(self):
        from apps.inventory.models import StockLot

        order, units = self.units(2)
        batch = services.qc_batch(actor=self.owner, batch_id=self.printed(units).pk, rejected_units=[units[1].pk])
        self.assertFalse(StockLot.objects.exists())
        self.assertEqual((batch.qty_good, batch.qty_rejected, batch.status), (1, 1, "closed"))
        self.assertFalse(batch.assignments.exists())
        self.assertEqual(set(batch.runs.values_list("status", flat=True)), {"qc_done"})
        self.assertEqual((self.codes("qc_done"), self.codes("rejected")), (["LP-0001"], ["LP-0002"]))
        self.assertEqual(self.status_of(order), "in_production")

        services.qc_batch(actor=self.owner, batch_id=self.printed([units[1]]).pk, rejected_units=[])
        self.assertEqual(self.codes("qc_done"), ["LP-0001", "LP-0002"])
        self.assertEqual(self.status_of(order), "ready")
        self.assertFalse(StockLot.objects.exists())

    def test_late_reject_moves_the_count_on_its_batch(self):
        order, units = self.units(2)
        batch = services.qc_batch(actor=self.owner, batch_id=self.printed(units).pk, rejected_units=[])
        self.assertEqual(self.reject("Production", units[0]).status_code, 200)
        batch.refresh_from_db()
        self.assertEqual((batch.qty_good, batch.qty_rejected), (1, 1))

    def test_reject_with_order_in_production_keeps_it_there(self):
        order, units = self.units(2)
        services.qc_batch(actor=self.owner, batch_id=self.printed(units).pk, rejected_units=[units[1].pk])
        self.assertEqual(self.status_of(order), "in_production")
        self.assertEqual(self.reject("Owner", units[0]).status_code, 200)
        self.assertEqual(self.status_of(order), "in_production")

    def test_qc_body_errors_over_http(self):
        _, units = self.units(1)
        litho_batch = self.printed(units)
        self.client.force_authenticate(self.owner)
        res = self.client.post(f"/api/v1/batches/{litho_batch.pk}/qc/", {"rejected_units": "x"}, format="json")
        self.assertEqual(res.status_code, 400)
        dino = make_product("DSK-005")
        plain = services.plan_batch(actor=self.owner, product=dino, qty_planned=1)
        print_run(self.owner, plain, make_printer("A1-05"), self.spool, hours=1, grams="5", qty=1)
        res = self.client.post(f"/api/v1/batches/{plain.pk}/qc/", {"rejected_units": []}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "close_required"))

    def test_all_good_makes_mixed_order_ready_only_with_batch_stock(self):
        from apps.core.tests.factories import finished_batch_lot

        dino = make_product("DSK-001")
        finished_batch_lot(self.owner, dino, make_printer("A1-09"), make_spool(), qty=3, good=3)
        order = sales.create_order(actor=self.owner, channel=self.whatsapp, customer=self.customer,
                                   items=[{"product": dino, "qty": 1}, {"product": self.litho, "qty": 1}])
        order = sales.confirm_order(actor=self.owner, order_id=order.pk)
        unit = LithophaneUnit.objects.get(order_item__order=order)
        LithophaneUnit.objects.filter(pk=unit.pk).update(status="approved", approved_at=timezone.now())
        # the batch item's stock is reserved and the only stock lot is the dino's own
        from apps.inventory.models import StockLot

        self.assertEqual(order.items.get(product=dino).reservations.get().qty, 1)
        services.qc_batch(actor=self.owner, batch_id=self.printed([unit]).pk, rejected_units=[])
        self.assertEqual(self.status_of(order), "ready")
        self.assertEqual(list(StockLot.objects.values_list("product__sku", flat=True)), ["DSK-001"])

    def test_bad_qc_bodies(self):
        _, units = self.units(1)
        batch = self.printed(units)
        with self.assertRaises(DomainError) as ctx:
            services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[999])
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("unit_not_in_batch", 400))
        planned = self.plan(self.units(1)[1])
        with self.assertRaises(DomainError) as ctx:
            services.qc_batch(actor=self.owner, batch_id=planned.pk, rejected_units=[])
        self.assertEqual(ctx.exception.code, "wrong_status")

    def test_a_failed_run_is_all_rejected_and_the_units_go_on_the_finished_run(self):
        _, units = self.units(2)
        batch = self.plan(units)
        failed = print_run(self.owner, batch, self.printer, self.spool, hours=1, grams="10", outcome="failed")
        good = print_run(self.owner, batch, self.printer, self.spool, hours=1, grams="20")
        services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[units[1].pk])
        self.assertEqual(list(failed.lines.values_list("qty_good", "qty_rejected")), [(0, 2)])
        self.assertEqual(list(good.lines.values_list("qty_good", "qty_rejected")), [(1, 1)])
        costing = services.batch_costing(batch)
        today = timezone.localdate()
        report = services.waste_report(today - timedelta(days=1), today, product=self.litho)
        self.assertEqual(report["total"], costing["waste"])  # the failed run whole + the reject on the good run
        self.assertEqual(report["failed_runs"][0]["failed_runs"], 1)
        self.assertEqual(report["parts"][0]["rejected"], 1)

    def test_counts_sent_to_the_unit_qc_are_refused(self):
        order, units = self.units(1)
        batch = self.printed(units)
        self.client.force_authenticate(self.owner)
        res = self.client.post(f"/api/v1/batches/{batch.pk}/qc/", {"qty_good": 1, "qty_rejected": 0}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "unit_qc_required"))
        batch.refresh_from_db()
        self.assertEqual(batch.status, "in_progress")

    def test_qc_over_http(self):
        order, units = self.units(2)
        batch = self.printed(units)
        self.client.force_authenticate(self.owner)
        res = self.client.post(f"/api/v1/batches/{batch.pk}/qc/", {"rejected_units": []}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIsNone(res.data["lot"])
        self.assertEqual((res.data["batch"]["qty_good"], res.data["batch"]["qty_rejected"]), (2, 0))
        self.assertEqual(self.status_of(order), "ready")

    def reject(self, role, unit, reason="crack across the face"):
        user = self.owner if role == "Owner" else make_user(role.lower(), role)
        self.client.force_authenticate(user)
        return self.client.post(f"/api/v1/lithophane/{unit.pk}/reject/", {"reason": reason}, format="json")

    def test_reject_after_qc_sends_order_back_to_production(self):
        order, units = self.units(1)
        services.qc_batch(actor=self.owner, batch_id=self.printed(units).pk, rejected_units=[])
        self.assertEqual(self.status_of(order), "ready")
        res = self.reject("Production", units[0])
        self.assertEqual((res.status_code, res.data["status"]), (200, "rejected"))
        self.assertEqual(self.status_of(order), "in_production")
        res = self.reject("Owner", units[0])  # already rejected
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
        # it can go onto a new plate
        self.assertEqual(self.plan(units).qty_planned, 1)

    def test_reject_refused_for_shipped_order_and_for_other_roles(self):
        order, units = self.units(1)
        services.qc_batch(actor=self.owner, batch_id=self.printed(units).pk, rejected_units=[])
        for role in ("Support", "Packing"):
            self.assertEqual(self.reject(role, units[0]).status_code, 403, role)
        order.__class__.objects.filter(pk=order.pk).update(status="shipped")
        res = self.reject("Owner", units[0])
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "order_not_active"))
        res = self.client.post(f"/api/v1/lithophane/{units[0].pk}/reject/", {}, format="json")
        self.assertEqual(res.status_code, 400)


class PlannableUnitsApiTests(LithophaneBatchFixture, APITestCase):
    def ids(self, product_id, user=None):
        self.client.force_authenticate(user or self.owner)
        res = self.client.get("/api/v1/lithophane/", {"plannable_for": product_id})
        self.assertEqual(res.status_code, 200)
        return sorted(row["id"] for row in res.data["results"]), res.data["results"]

    def test_only_units_plan_batch_would_accept(self):
        _, ready = self.units(2)
        _, waiting = self.units(1, approved=False)  # awaiting photo
        _, other = self.units(1, product=self.other_litho)
        _, on_plate = self.units(1)
        self.plan(on_plate)  # in an open batch now
        cancelled_order, cancelled = self.units(1)
        sales.cancel_order(actor=self.owner, order_id=cancelled_order.pk)

        ids, rows = self.ids(self.litho.pk)
        self.assertEqual(ids, sorted(u.pk for u in ready))
        self.assertEqual({r["product"] for r in rows}, {self.litho.pk})
        for unit in (*waiting, *other, *on_plate, *cancelled):
            self.assertNotIn(unit.pk, ids)
        self.assertEqual(self.ids(self.other_litho.pk)[0], [other[0].pk])

    def test_rejected_unit_from_a_finished_batch_can_be_replanned(self):
        _, (unit,) = self.units(1)
        batch = self.plan([unit])
        LithophaneUnit.objects.filter(pk=unit.pk).update(status="rejected")
        PrintBatch.objects.filter(pk=batch.pk).update(status="closed")
        self.assertEqual(self.ids(self.litho.pk)[0], [unit.pk])

    def test_production_can_list_and_order_status_counts(self):
        from apps.sales.models import SalesOrder

        in_production, (a,) = self.units(1)
        SalesOrder.objects.filter(pk=in_production.pk).update(status="in_production")
        new_order, (b,) = self.units(1)
        SalesOrder.objects.filter(pk=new_order.pk).update(status="new")  # not confirmed yet
        maker = make_user("maker", "Production")
        self.assertEqual(self.ids(self.litho.pk, maker)[0], [a.pk])

    def test_inactive_product_lists_nothing(self):
        self.units(1)
        type(self.litho).objects.filter(pk=self.litho.pk).update(active=False)
        self.assertEqual(self.ids(self.litho.pk)[0], [])

    def test_bad_id_gives_an_empty_list(self):
        self.units(1)
        self.assertEqual(self.ids("abc")[0], [])

    def test_the_list_matches_what_plan_batch_accepts(self):
        self.units(2)
        _, rows = self.ids(self.litho.pk)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[r["id"] for r in rows])
        self.assertEqual(batch.qty_planned, 2)
        self.assertEqual(self.ids(self.litho.pk)[0], [])


class BatchUnitsFilterTests(LithophaneBatchFixture, APITestCase):
    def test_lists_the_units_of_one_batch(self):
        _, first = self.units(2)
        _, second = self.units(1)
        batch = self.plan(first)
        self.plan(second)
        self.client.force_authenticate(make_user("maker", "Production"))
        res = self.client.get("/api/v1/lithophane/", {"batch": batch.pk})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(sorted(r["id"] for r in res.data["results"]), sorted(u.pk for u in first))
        self.assertEqual(self.client.get("/api/v1/lithophane/", {"batch": "x"}).data["count"], 0)
