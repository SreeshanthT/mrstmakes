"""Closing a batch into product and parts stock (docs/04 "Plan, assign, print", step 6; #111)."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.exceptions import DomainError
from apps.core.tests.factories import make_printer, make_user
from apps.inventory import services as inventory
from apps.inventory.models import PartStockLot, StockLot
from apps.production import services
from apps.production.models import PrintBatch, PrinterAssignment
from apps.production.tests.test_lithophane_batches import LithophaneBatchFixture
from apps.production.tests.test_summary import SummaryFixture


class CloseTests(SummaryFixture, TestCase):
    def test_close_dino_into_stock_and_parts_stock(self):
        self.run_qc(10, 20, at=0)  # 10 heads, 20 legs
        self.run_qc(0, 18, at=1)  # 18 more legs: 38 legs -> 9 products, 2 legs left, 1 head left
        cost = services.batch_costing(self.batch)
        batch, lot, parts = services.close_batch(actor=self.owner, batch_id=self.batch.pk, use_part_stock=False,
                                                 location="Shelf B")
        self.assertEqual((batch.status, batch.qty_good, lot.on_hand, lot.location), ("closed", 9, 9, "Shelf B"))
        pieces = {p["name"]: Decimal(p["piece_cost"]) for p in cost["parts"]}
        self.assertEqual(lot.unit_cost, (pieces["Head"] + 4 * pieces["Leg"]).quantize(Decimal("0.01")))
        left = {p.part.name: (p.on_hand, p.unit_cost) for p in parts}
        self.assertEqual(left, {"Head": (1, pieces["Head"]), "Leg": (2, pieces["Leg"])})
        self.assertFalse(PrinterAssignment.objects.filter(batch=batch).exists())
        self.assertEqual(batch.cost_per_good_unit, lot.unit_cost)  # no waste: product cost
        self.assertIsNotNone(batch.ended_at)

    def test_the_next_batch_uses_the_leftover_parts(self):
        self.run_qc(10, 20, at=0)
        self.run_qc(0, 18, at=1)
        services.close_batch(actor=self.owner, batch_id=self.batch.pk)
        nxt = services.plan_batch(actor=self.owner, product=self.dino, qty_planned=1)
        services.assign_printer(actor=self.owner, printer_id=self.a1.pk, batch_id=nxt.pk)
        self.batch = nxt
        self.run_qc(0, 2, at=3)  # 2 legs printed; 1 head and 2 legs come from parts stock
        batch, lot, parts = services.close_batch(actor=self.owner, batch_id=nxt.pk)
        self.assertEqual((batch.qty_good, lot.on_hand, parts), (1, 1, []))
        self.assertEqual(sum(p.on_hand for p in PartStockLot.objects.all()), 0)

    def test_use_part_stock_false_leaves_the_stock(self):
        inventory.receive_parts(actor=self.owner, part=self.parts["Head"], batch=None, qty=5, unit_cost=1)
        self.run_qc(0, 8, at=0)
        batch, lot, _ = services.close_batch(actor=self.owner, batch_id=self.batch.pk, use_part_stock=False)
        self.assertEqual((batch.qty_good, lot), (0, None))
        self.assertEqual(inventory.parts_available(self.parts["Head"]), 5)

    def test_close_is_refused_while_runs_are_open(self):
        run = self.start(self.a1)
        with self.assertRaises(DomainError) as err:
            services.close_batch(actor=self.owner, batch_id=self.batch.pk)
        self.assertEqual(err.exception.code, "runs_open")
        self.finish(run, hours=1, lines=self.lines(1, 4))  # printed, not QC'd
        with self.assertRaises(DomainError) as err:
            services.close_batch(actor=self.owner, batch_id=self.batch.pk)
        self.assertEqual(err.exception.code, "runs_open")

    def test_a_batch_with_nothing_printed_is_cancelled_not_closed(self):
        PrintBatch.objects.filter(pk=self.batch.pk).update(status="in_progress")
        with self.assertRaises(DomainError) as err:
            services.close_batch(actor=self.owner, batch_id=self.batch.pk)
        self.assertEqual(err.exception.code, "nothing_printed")

    def test_a_closed_batch_answers_with_what_its_close_made(self):
        inventory.receive_parts(actor=self.owner, part=self.parts["Head"], batch=None, qty=2, unit_cost=1)
        self.run_qc(0, 8, at=0)  # 8 legs, heads from parts stock
        batch, lot, _ = services.close_batch(actor=self.owner, batch_id=self.batch.pk)
        self.assertEqual(services.batch_summary(batch)["complete_products"], 2)
        cost = services.batch_costing(batch)
        self.assertEqual((cost["complete_products"], cost["cost_per_good_unit"]), (2, str(batch.cost_per_good_unit)))

    def test_a_batch_level_product_with_parts_still_counts_in_the_reject_rate(self):
        from apps.catalog import services as catalog
        from apps.core.dashboard import reject_rate
        from apps.core.tests.factories import finished_batch_lot, make_product, make_spool

        cat = make_product("CAT-01", name="Cat")
        catalog.create_part(actor=self.owner, product_id=cat.pk, name="Ear", qty_per_product=2)
        finished_batch_lot(self.owner, cat, make_printer("A1-50"), make_spool(), qty=10, good=8)
        rows = {r["printer"]: (r["good"], r["rejected"]) for r in reject_rate()}
        self.assertEqual(rows["A1-50"], (8, 2))

    def test_waste_is_in_the_cost_per_good_unit(self):
        self.run_qc(4, 16, good_heads=3, at=0)  # 1 head rejected
        batch, lot, _ = services.close_batch(actor=self.owner, batch_id=self.batch.pk)
        self.assertEqual(batch.qty_good, 3)
        self.assertGreater(batch.cost_per_good_unit, lot.unit_cost)

    def test_the_price_suggestion_finds_the_closed_batch(self):
        from apps.sales import services as sales

        self.run_qc(4, 16, at=0)
        batch, lot, _ = services.close_batch(actor=self.owner, batch_id=self.batch.pk)
        self.assertEqual(sales.latest_cost_batch(self.dino), batch)
        self.assertEqual(services.cost_per_good_unit(batch), batch.cost_per_good_unit)

    def test_batch_level_batches_close_through_qc(self):
        old = services.plan_batch(actor=self.owner, printer=make_printer("A1-09"), product=self.dino, qty_planned=1)
        with self.assertRaises(DomainError) as err:
            services.close_batch(actor=self.owner, batch_id=old.pk)
        self.assertEqual(err.exception.code, "wrong_status")


class LithophaneCloseTests(LithophaneBatchFixture, TestCase):
    def test_unit_qc_closes_a_lithophane_batch_printed_in_runs(self):
        _, units = self.units(3)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[u.pk for u in units])
        printer = make_printer("A1-41")
        services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=printer.pk,
                                 started_at=timezone.now() - timedelta(hours=2))
        with self.assertRaises(DomainError) as err:
            services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[])
        self.assertEqual(err.exception.code, "runs_open")
        services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.started_at + timedelta(hours=1),
                            outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("30")}])
        batch, lot = services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[units[0].pk])
        self.assertEqual((batch.status, batch.qty_good, batch.qty_rejected, lot), ("closed", 2, 1, None))
        self.assertFalse(StockLot.objects.exists())
        line = batch.runs.get().lines.get()
        self.assertEqual((batch.runs.get().status, line.qty_good, line.qty_rejected), ("qc_done", 2, 1))
        self.assertIsNotNone(services.cost_per_good_unit(batch))
        # a late reject still moves the counts
        from apps.fulfilment import services as fulfilment

        before = services.cost_per_good_unit(batch)
        fulfilment.reject_unit(actor=self.owner, unit_id=units[1].pk, reason="crack found")
        batch.refresh_from_db()
        self.assertEqual((batch.qty_good, batch.qty_rejected), (1, 2))
        self.assertEqual(services.cost_per_good_unit(batch), (before * 2).quantize(Decimal("0.01")))  # 2 good -> 1


class CloseApiTests(SummaryFixture, APITestCase):
    def test_close_over_http_and_roles(self):
        self.run_qc(4, 16, at=0)
        runner = make_user("runner", perms=["production.view_printbatch", "production.run_printbatch"])
        self.client.force_authenticate(runner)
        self.assertEqual(self.client.post(f"/api/v1/batches/{self.batch.pk}/close/", {}, format="json").status_code,
                         403)
        self.client.force_authenticate(make_user("maker", "Production"))
        res = self.client.post(f"/api/v1/batches/{self.batch.pk}/close/", {"location": "A1"}, format="json")
        self.assertEqual((res.status_code, res.data["batch"]["status"], res.data["lot"]["on_hand"]),
                         (200, "closed", 4), res.data)
        self.assertNotIn("unit_cost", res.data["lot"])  # no view_costs
        res = self.client.post(f"/api/v1/batches/{self.batch.pk}/close/", {}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
