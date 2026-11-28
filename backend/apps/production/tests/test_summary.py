"""Batch summary and cost from its runs (docs/05 "Cost snapshot", #110)."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.inventory import services as inventory
from apps.production import services
from apps.production.tests.test_lithophane_batches import LithophaneBatchFixture
from apps.production.tests.test_runs import DinoFixture


class SummaryFixture(DinoFixture):
    def run_qc(self, heads, legs, good_heads=None, good_legs=None, at=0, outcome="finished", printer=None):
        run = self.start(printer or self.a1, self.t0 + timedelta(hours=at))
        run = self.finish(run, hours=1, lines=self.lines(heads, legs), outcome=outcome)
        rows = []
        for ln in run.lines.select_related("part"):
            good = good_heads if ln.part.name == "Head" else good_legs
            good = ln.qty_printed if good is None else good
            if outcome != "finished":
                good = 0
            rows.append({"line": ln.pk, "qty_good": good, "qty_rejected": ln.qty_printed - good})
        return services.qc_run(actor=self.owner, run_id=run.pk, lines=rows)


class BatchSummaryTests(SummaryFixture, TestCase):
    def rows(self):
        return {r["name"]: r for r in services.batch_summary(self.batch)["parts"]}

    def test_complete_products_are_the_shortest_part(self):
        self.run_qc(4, 20, at=0)  # 4 heads, 20 legs
        self.run_qc(6, 20, good_legs=18, at=1)  # 6 heads, 18 good legs
        summary = services.batch_summary(self.batch)
        rows = self.rows()
        self.assertEqual((rows["Head"]["needed"], rows["Head"]["good"], rows["Head"]["to_print"]), (10, 10, 0))
        self.assertEqual((rows["Leg"]["needed"], rows["Leg"]["good"], rows["Leg"]["rejected"], rows["Leg"]["to_print"]),
                         (40, 38, 2, 2))
        self.assertEqual(summary["complete_products"], 9)  # 38 // 4

    def test_awaiting_qc_and_parts_stock_count_toward_what_is_left(self):
        run = self.start(self.a1)
        self.finish(run, hours=1, lines=self.lines(2, 8))  # printed, not QC'd
        inventory.receive_parts(actor=self.owner, part=self.parts["Leg"], batch=None, qty=12, unit_cost=1)
        rows = self.rows()
        self.assertEqual((rows["Leg"]["awaiting_qc"], rows["Leg"]["in_part_stock"], rows["Leg"]["to_print"]),
                         (8, 12, 20))
        summary = services.batch_summary(self.batch)
        self.assertEqual((summary["complete_products"], summary["complete_with_part_stock"]), (0, 0))

    def test_a_product_without_parts_is_one_row(self):
        key = make_product("KEY-01", name="Keychain")
        batch = services.plan_batch(actor=self.owner, product=key, qty_planned=5)
        row = services.batch_summary(batch)["parts"][0]
        self.assertEqual((row["part"], row["needed"], row["to_print"]), (None, 5, 5))


class BatchCostTests(SummaryFixture, TestCase):
    def test_costs_parts_waste_and_unit_cost(self):
        self.run_qc(4, 8, good_heads=4, good_legs=8, at=0)  # 55.60 by weight: heads 37.07, legs 18.53
        self.run_qc(4, 8, good_heads=3, good_legs=8, at=1, printer=self.a2)  # 1 head rejected
        self.run_qc(4, 8, at=2, outcome="failed")  # a failed run: all waste
        cost = services.batch_costing(self.batch)
        totals = [Decimal(r["total"]) for r in cost["runs"]]
        self.assertEqual(Decimal(cost["batch_cost"]), sum(totals))
        parts = {p["name"]: p for p in cost["parts"]}
        self.assertEqual((parts["Head"]["good"], parts["Leg"]["good"]), (7, 16))
        head_piece, leg_piece = Decimal(parts["Head"]["piece_cost"]), Decimal(parts["Leg"]["piece_cost"])
        self.assertEqual(Decimal(cost["product_cost"]), head_piece + 4 * leg_piece)
        # waste: the failed run whole, plus the rejected head of run 2
        failed_total = totals[2]
        run2_head = self.batch.runs.order_by("id")[1].lines.get(part=self.parts["Head"]).unit_cost
        self.assertEqual(Decimal(cost["waste"]), failed_total + run2_head)
        self.assertEqual(cost["complete_products"], 4)  # 16 legs // 4
        self.assertEqual(Decimal(cost["cost_per_good_unit"]),
                         (Decimal(cost["product_cost"]) + Decimal(cost["waste_per_product"])).quantize(Decimal("0.01")))

    def test_no_complete_product_has_no_unit_cost(self):
        self.run_qc(4, 0, at=0)
        cost = services.batch_costing(self.batch)
        self.assertEqual((cost["complete_products"], cost["cost_per_good_unit"]), (0, None))

    def test_a_batch_level_batch_keeps_its_figure(self):
        product, printer, spool = make_product("OLD-01"), make_printer("A1-30"), make_spool()
        batch, _ = finished_batch_lot(self.owner, product, printer, spool, qty=9, good=8)
        cost = services.batch_costing(batch)
        self.assertEqual((cost["batch_cost"], cost["cost_per_good_unit"], cost["waste"]), ("82.60", "10.33", None))


class SummaryFollowUps(SummaryFixture, TestCase):
    """From the #110 review."""

    def test_a_failed_run_before_qc_is_not_counted_as_coming(self):
        run = self.start(self.a1)
        self.finish(run, hours=1, lines=self.lines(4, 16), outcome="failed")
        rows = {r["name"]: r for r in services.batch_summary(self.batch)["parts"]}
        self.assertEqual((rows["Leg"]["awaiting_qc"], rows["Leg"]["rejected"], rows["Leg"]["to_print"]), (0, 16, 40))
        self.assertEqual(rows["Head"]["to_print"], 10)

    def test_skipped_pieces_and_a_stopped_run_are_waste(self):
        run = self.start(self.a1)
        run = self.finish(run, hours=1, lines=self.lines(4, 8))
        run.lines.filter(part=self.parts["Leg"]).update(qty_skipped=2)
        leg = run.lines.get(part=self.parts["Leg"])
        services.qc_run(actor=self.owner, run_id=run.pk, lines=[
            {"line": run.lines.get(part=self.parts["Head"]).pk, "qty_good": 4, "qty_rejected": 0},
            {"line": leg.pk, "qty_good": 6, "qty_rejected": 0}])
        stopped = self.run_qc(4, 8, at=2, outcome="failed")
        from apps.production.models import PrintRun

        PrintRun.objects.filter(pk=stopped.pk).update(outcome="stopped")
        cost = services.batch_costing(self.batch)
        stopped_total = Decimal(cost["runs"][1]["total"])
        self.assertEqual(Decimal(cost["waste"]), stopped_total + 2 * leg.unit_cost)

    def test_an_inactive_part_leaves_the_summary_but_not_the_waste(self):
        self.run_qc(4, 8, good_heads=3)
        from apps.catalog import services as catalog

        catalog.update_part(actor=self.owner, part_id=self.parts["Head"].pk, active=False)
        cost = services.batch_costing(self.batch)
        self.assertEqual([p["name"] for p in cost["parts"]], ["Leg"])
        self.assertGreater(Decimal(cost["waste"]), 0)  # the rejected head still counts


class LithophaneSummaryTests(LithophaneBatchFixture, TestCase):
    def test_units_awaiting_check_and_their_cost(self):
        from django.utils import timezone

        _, units = self.units(3)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[u.pk for u in units])
        printer = make_printer("A1-40")
        services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=printer.pk,
                                 started_at=timezone.now() - timedelta(hours=2))
        services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.started_at + timedelta(hours=1),
                            outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("30")}])
        row = services.batch_summary(batch)["parts"][0]
        self.assertEqual((row["awaiting_qc"], row["to_print"]), (3, 0))
        units[0].__class__.objects.filter(pk__in=[u.pk for u in units[:2]]).update(status="qc_done")
        units[0].__class__.objects.filter(pk=units[2].pk).update(status="rejected")
        cost = services.batch_costing(batch)
        piece = (Decimal(cost["batch_cost"]) / 3).quantize(Decimal("0.01"))
        self.assertEqual((cost["product_cost"], cost["waste"], cost["complete_products"]),
                         (str(piece), str(piece), 2))
        self.assertIsNotNone(cost["cost_per_good_unit"])


class SummaryApiTests(SummaryFixture, APITestCase):
    def test_summary_for_production_cost_for_view_costs(self):
        self.run_qc(4, 8)
        self.client.force_authenticate(make_user("maker", "Production"))
        res = self.client.get(f"/api/v1/batches/{self.batch.pk}/summary/")
        self.assertEqual((res.status_code, res.data["complete_products"]), (200, 2))
        self.assertEqual(self.client.get(f"/api/v1/batches/{self.batch.pk}/cost/").status_code, 403)
        self.client.force_authenticate(self.owner)
        res = self.client.get(f"/api/v1/batches/{self.batch.pk}/cost/")
        self.assertEqual((res.status_code, len(res.data["runs"])), (200, 1))
