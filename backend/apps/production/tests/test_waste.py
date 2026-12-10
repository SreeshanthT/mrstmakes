"""The waste report (docs/05 "Cost snapshot", docs/06; #112)."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.tests.factories import make_product, make_user
from apps.inventory import services as inventory
from apps.production import services
from apps.production.models import PrintRun
from apps.production.tests.test_summary import SummaryFixture


class WasteReportTests(SummaryFixture, TestCase):
    def period(self):
        today = timezone.localdate()
        return today - timedelta(days=2), today

    def test_rejects_skips_failed_runs_and_scrap_add_up(self):
        r1 = self.run_qc(4, 8, good_legs=6, at=0)  # 2 legs rejected
        self.run_qc(4, 8, at=1, outcome="failed")  # the whole run
        leg = r1.lines.get(part=self.parts["Leg"])
        r3 = self.start(self.a2, self.t0 + timedelta(hours=3))
        r3 = self.finish(r3, hours=1, lines=self.lines(0, 8))
        r3.lines.filter(part=self.parts["Leg"]).update(qty_skipped=1)
        lot = inventory.receive_parts(actor=self.owner, part=self.parts["Head"], batch=None, qty=3,
                                      unit_cost=Decimal("4.00"))
        inventory.scrap_parts(actor=self.owner, lot=lot, qty=2, reason="cracked")
        report = services.waste_report(*self.period())
        rows = {r["name"]: r for r in report["parts"]}
        r3_leg = r3.lines.get(part=self.parts["Leg"]).unit_cost
        self.assertEqual((rows["Leg"]["rejected"], Decimal(rows["Leg"]["rejected_cost"])), (2, 2 * leg.unit_cost))
        self.assertEqual((rows["Leg"]["skipped"], Decimal(rows["Leg"]["skipped_cost"])), (1, r3_leg))
        self.assertEqual((rows["Head"]["scrapped"], rows["Head"]["scrapped_cost"]), (2, "8.00"))
        failed = report["failed_runs"][0]
        self.assertEqual(failed["failed_runs"], 1)
        expected = 2 * leg.unit_cost + r3_leg + Decimal("8.00") + Decimal(failed["failed_cost"])
        self.assertEqual(Decimal(report["total"]), expected)
        print_cost = sum((r.filament_cost + r.electricity_cost + r.wear_cost for r in PrintRun.objects.all()),
                         Decimal(0))
        self.assertEqual(Decimal(report["print_cost"]), print_cost)
        self.assertEqual(report["share_pct"], str((expected * 100 / print_cost).quantize(Decimal("0.1"))))

    def test_the_period_and_the_product_filter(self):
        self.run_qc(4, 8, good_legs=6, at=0)
        today = timezone.localdate()
        before = services.waste_report(today - timedelta(days=30), today - timedelta(days=10))
        self.assertEqual((before["total"], before["parts"]), ("0.00", []))
        other = make_product("CAT-01", name="Cat")
        self.assertEqual(services.waste_report(*self.period(), product=other)["total"], "0.00")
        self.assertNotEqual(services.waste_report(*self.period(), product=self.dino)["total"], "0.00")


class WasteFollowUps(SummaryFixture, TestCase):
    """From the #112 review: the report and the batch cost agree run by run."""

    def test_report_and_batch_cost_agree(self):
        self.run_qc(4, 8, good_legs=6, at=0)
        self.run_qc(4, 8, at=1, outcome="failed")
        cost = services.batch_costing(self.batch)
        today = timezone.localdate()
        self.assertEqual(services.waste_report(today - timedelta(days=1), today)["total"], cost["waste"])

    def test_a_cancelled_run_is_left_out_and_a_stopped_run_is_whole(self):
        cancelled = self.start(self.a2)
        services.cancel_run(actor=self.owner, run_id=cancelled.pk)
        stopped = self.run_qc(4, 8, at=0, outcome="failed")
        PrintRun.objects.filter(pk=stopped.pk).update(outcome="stopped")
        today = timezone.localdate()
        report = services.waste_report(today - timedelta(days=1), today)
        self.assertEqual(report["failed_runs"][0]["failed_runs"], 1)

    def test_the_ist_day_boundary(self):
        from zoneinfo import ZoneInfo

        run = self.run_qc(4, 8, good_legs=6, at=0)
        day = timezone.localdate() - timedelta(days=5)
        late = timezone.datetime.combine(day, timezone.datetime.min.time(), tzinfo=ZoneInfo("Asia/Kolkata"))
        PrintRun.objects.filter(pk=run.pk).update(started_at=late - timedelta(hours=2),
                                                  ended_at=late - timedelta(minutes=1))  # 23:59 IST the day before
        self.assertEqual(services.waste_report(day, day)["total"], "0.00")
        self.assertNotEqual(services.waste_report(day - timedelta(days=1), day - timedelta(days=1))["total"], "0.00")

    def test_a_lithophane_reject_is_waste(self):
        from apps.production.tests.test_lithophane_batches import LithophaneBatchFixture
        from apps.core.tests.factories import batches_by_hand, make_printer
        from apps.sales.models import Channel, Customer

        batches_by_hand()
        helper = LithophaneBatchFixture()
        helper.owner, helper.whatsapp = self.owner, Channel.objects.get(code="whatsapp")
        helper.customer = Customer.objects.create(name="Anu")
        helper.litho = make_product("LTH-A5", name="Lithophane A5", tracking_level="unit")
        _, units = helper.units(2)
        batch = services.plan_batch(actor=self.owner, product=helper.litho, lithophane_units=[u.pk for u in units])
        printer = make_printer("A1-61")
        services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=batch.pk)
        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=printer.pk,
                                 started_at=timezone.now() - timedelta(hours=2))
        services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.started_at + timedelta(hours=1),
                            outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("20")}])
        services.qc_batch(actor=self.owner, batch_id=batch.pk, rejected_units=[units[0].pk])
        today = timezone.localdate()
        report = services.waste_report(today - timedelta(days=1), today, product=helper.litho)
        self.assertEqual(report["total"], services.batch_costing(batch)["waste"])
        self.assertNotEqual(report["total"], "0.00")


class WasteApiTests(SummaryFixture, APITestCase):
    def test_owner_reads_the_report_and_others_do_not(self):
        self.run_qc(4, 8, good_legs=6)
        self.client.force_authenticate(self.owner)
        today = timezone.localdate()
        month = self.client.get("/api/v1/reports/waste/")
        self.assertEqual(month.status_code, 200, month.data)
        self.assertEqual((month.data["from"], month.data["to"]), (today.replace(day=1).isoformat(), today.isoformat()))
        # the fixture's runs start hours ago, which can be last month just after midnight on the 1st,
        # so the money check asks for a period that surely holds them
        res = self.client.get(f"/api/v1/reports/waste/?from={today - timedelta(days=2)}&to={today}")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertNotEqual(res.data["total"], "0.00")
        for bad in ("?from=yesterday", "?from=2026-12-02&to=2026-12-01", "?product=999999", "?product=x",
                    "?to=9999-12-31"):
            with self.subTest(bad):
                self.assertEqual(self.client.get(f"/api/v1/reports/waste/{bad}").status_code, 400)
        dash = self.client.get("/api/v1/dashboard/").data["waste"]  # month to date, like the default
        self.assertEqual(dash["total"], month.data["total"])
        self.client.force_authenticate(make_user("maker", "Production"))
        self.assertEqual(self.client.get("/api/v1/reports/waste/").status_code, 403)
        self.assertNotIn("waste", self.client.get("/api/v1/dashboard/").data)
