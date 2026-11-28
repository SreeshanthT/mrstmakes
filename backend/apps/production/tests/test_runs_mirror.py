"""Every print on the batch-level path also writes its run (P1.8, #100): same times, spools and costs,
and the batch answers carry the runs."""
import importlib
from datetime import timedelta
from decimal import Decimal

from django.apps import apps as django_apps
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog import services as catalog
from apps.catalog.models import Printer
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.production import services
from apps.production.tests.test_lithophane_batches import LithophaneBatchFixture
from apps.production.models import Bridge, PrintBatch, PrintRun, PrintRunLine, PrintRunSpoolUsage


class RunMirrorTests(TestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.product, self.printer, self.spool = make_product(), make_printer(), make_spool()

    def test_start_finish_and_qc_write_the_run(self):
        batch = services.plan_batch(actor=self.owner, printer=self.printer, product=self.product, qty_planned=9)
        batch = services.start_batch(actor=self.owner, batch_id=batch.pk, slot_spools={"1": self.spool.pk})
        run = PrintRun.objects.get(batch=batch)
        self.assertEqual((run.status, run.outcome, run.printer, run.started_at, run.slot_spools),
                         ("printing", "", self.printer, batch.started_at, {"1": self.spool.pk}))
        self.assertEqual(run.tariff["slots"], [{"start": "00:00", "end": "00:00", "rate_per_kwh": "8.00"}])
        services.finish_batch(actor=self.owner, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=2),
                              spools=[{"spool": self.spool, "grams_used": Decimal("90")}])
        batch.refresh_from_db()
        run.refresh_from_db()
        self.assertEqual((run.status, run.outcome, run.ended_at, run.finished_by),
                         ("printed", "finished", batch.ended_at, "manual"))
        self.assertEqual((run.filament_cost, run.electricity_cost, run.wear_cost),
                         (batch.filament_cost, batch.electricity_cost, batch.wear_cost))
        self.assertEqual(list(PrintRunSpoolUsage.objects.filter(run=run).values_list("spool", "grams_used")),
                         [(self.spool.pk, Decimal("90.00"))])
        line = PrintRunLine.objects.get(run=run)
        self.assertEqual((line.implicit, line.part, line.qty_printed, line.cost), (True, None, 9, Decimal("82.60")))
        self.assertEqual(services.batch_cost(batch), Decimal("82.60"))  # 81.00 filament + 1.60 electricity
        batch, lot = services.qc_batch(actor=self.owner, batch_id=batch.pk, qty_good=8, qty_rejected=1, location="A")
        run.refresh_from_db()
        line.refresh_from_db()
        self.assertEqual((run.status, line.qty_good, line.qty_rejected), ("qc_done", 8, 1))
        self.assertEqual(lot.unit_cost, Decimal("10.33"))  # unchanged: 82.60 / 8

    def test_cancel_cancels_the_printing_run(self):
        batch = services.plan_batch(actor=self.owner, printer=self.printer, product=self.product, qty_planned=2)
        services.start_batch(actor=self.owner, batch_id=batch.pk)
        services.cancel_batch(actor=self.owner, batch_id=batch.pk)
        self.assertEqual(PrintRun.objects.get(batch=batch).status, "cancelled")
        # the printer can print again: no run is left printing on it
        again = services.plan_batch(actor=self.owner, printer=self.printer, product=self.product, qty_planned=2)
        services.start_batch(actor=self.owner, batch_id=again.pk)

    def test_a_product_with_parts_gets_no_line_on_this_path(self):
        catalog.create_part(actor=self.owner, product_id=self.product.pk, name="Leg", qty_per_product=4)
        batch, _ = finished_batch_lot(self.owner, self.product, self.printer, self.spool)
        run = PrintRun.objects.get(batch=batch)
        self.assertEqual((run.status, run.lines.count()), ("qc_done", 0))

    def test_a_failed_job_on_a_connected_printer_is_a_failed_run(self):
        printer = make_printer("A1-02", connection="bambu_lan", host="10.0.0.6", serial_no="SN2")
        bridge = Bridge.objects.create(name="shop", token_hash="y" * 64)
        batch = services.plan_batch(actor=self.owner, printer=printer, product=self.product, qty_planned=4)
        batch = services.start_batch(actor=self.owner, batch_id=batch.pk, slot_spools={"1": self.spool.pk})
        t0 = batch.started_at

        def report(minutes, state, progress):
            services.record_statuses(bridge=bridge, reports=[{
                "printer": printer.pk, "state": state, "reported_at": t0 + timedelta(minutes=minutes),
                "job_name": "plate", "job_file": "plate.3mf", "progress_pct": progress, "layer": None,
                "total_layers": None, "remaining_min": None, "nozzle_temp": None, "bed_temp": None,
                "error_code": "", "estimate_minutes": 60, "estimate_grams": {"1": Decimal("40")}}])

        report(1, "printing", 0)
        report(30, "failed", 50)
        run = PrintRun.objects.get(batch=batch)
        self.assertEqual((run.status, run.outcome, run.finished_by, run.job_name), ("printed", "failed", "printer", "plate"))
        self.assertEqual(run.started_at, t0 + timedelta(minutes=1))
        self.assertEqual(run.printer_report["state"], "failed")
        self.assertEqual(run.usages.get().grams_used, Decimal("20.00"))
        self.assertEqual(Printer.objects.get(pk=printer.pk).status, "free")


class MoreRunMirrorTests(TestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.product, self.spool = make_product(), make_spool()
        self.printer = make_printer("A1-03", connection="bambu_lan", host="10.0.0.7", serial_no="SN3")
        self.bridge = Bridge.objects.create(name="shop", token_hash="z" * 64)

    def report(self, t0, minutes, state, progress, grams=None):
        services.record_statuses(bridge=self.bridge, reports=[{
            "printer": self.printer.pk, "state": state, "reported_at": t0 + timedelta(minutes=minutes),
            "job_name": "plate", "job_file": "plate.3mf", "progress_pct": progress, "layer": None,
            "total_layers": None, "remaining_min": None, "nozzle_temp": None, "bed_temp": None, "error_code": "",
            "estimate_minutes": 60, "estimate_grams": grams if grams is not None else {"1": Decimal("40")}}])

    def start(self, slots):
        batch = services.plan_batch(actor=self.owner, printer=self.printer, product=self.product, qty_planned=4)
        return services.start_batch(actor=self.owner, batch_id=batch.pk, slot_spools=slots)

    def test_a_stopped_job_is_a_stopped_run(self):
        batch = self.start({"1": self.spool.pk})
        self.report(batch.started_at, 1, "printing", 0)
        self.report(batch.started_at, 20, "printing", 25)
        self.report(batch.started_at, 21, "idle", 0)
        run = PrintRun.objects.get(batch=batch)
        self.assertEqual((run.status, run.outcome, run.usages.get().grams_used), ("printed", "stopped", Decimal("10.00")))

    def test_a_run_waiting_for_a_person_keeps_no_outcome_then_takes_it_at_the_manual_finish(self):
        batch = self.start({"2": self.spool.pk})  # filament 1 has no spool
        self.report(batch.started_at, 1, "printing", 0, grams={"1": Decimal("40"), "2": Decimal("5")})
        self.report(batch.started_at, 30, "failed", 50, grams={"1": Decimal("40"), "2": Decimal("5")})
        run = PrintRun.objects.get(batch=batch)
        self.assertEqual((run.status, run.outcome, run.printer_report["pending_reason"]),
                         ("printing", "", "spools_not_matched"))
        services.finish_batch(actor=self.owner, batch_id=batch.pk, ended_at=batch.started_at + timedelta(minutes=30),
                              spools=[{"spool": self.spool, "grams_used": Decimal("22")}])
        run.refresh_from_db()
        self.assertEqual((run.status, run.outcome, run.finished_by), ("printed", "failed", "manual"))

    def test_a_late_estimate_finishes_the_run(self):
        batch = self.start({"1": self.spool.pk})
        self.report(batch.started_at, 1, "printing", 0, grams={})
        self.report(batch.started_at, 40, "finished", 100, grams={})
        run = PrintRun.objects.get(batch=batch)
        self.assertEqual((run.status, run.printer_report["pending_reason"]), ("printing", "no_estimate"))
        self.report(batch.started_at, 41, "finished", 100)
        run.refresh_from_db()
        self.assertEqual((run.status, run.outcome, run.usages.get().grams_used), ("printed", "finished", Decimal("40.00")))

    def test_a_printing_run_keeps_the_printer_busy_for_a_new_start(self):
        batch = self.start({"1": self.spool.pk})
        Printer.objects.filter(pk=self.printer.pk).update(status="free")  # e.g. edited by hand
        other = services.plan_batch(actor=self.owner, printer=self.printer, product=self.product, qty_planned=1)
        from apps.core.exceptions import DomainError

        with self.assertRaises(DomainError) as err:
            services.start_batch(actor=self.owner, batch_id=other.pk)
        self.assertEqual(err.exception.code, "printer_not_free")
        self.assertEqual(PrintRun.objects.filter(batch=batch, status="printing").count(), 1)


class LithophaneRunTests(LithophaneBatchFixture, TestCase):
    def test_unit_qc_copies_onto_the_runs_line(self):
        fixture = self
        _, units = fixture.units(3)
        batch = fixture.plan(units)
        batch = services.start_batch(actor=fixture.owner, batch_id=batch.pk)
        services.finish_batch(actor=fixture.owner, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=1),
                              spools=[{"spool": fixture.spool, "grams_used": Decimal("30")}])
        services.qc_batch(actor=fixture.owner, batch_id=batch.pk, rejected_units=[units[0].pk])
        line = PrintRun.objects.get(batch=batch).lines.get()
        self.assertEqual((line.implicit, line.qty_printed, line.qty_good, line.qty_rejected), (True, 3, 2, 1))


class BackfillTests(TestCase):
    def test_old_batches_become_one_run_with_the_same_figures(self):
        owner = make_user("owner")
        product, printer, spool = make_product(), make_printer(), make_spool()
        done, lot = finished_batch_lot(owner, product, printer, spool, qty=9, good=8)
        planned = services.plan_batch(actor=owner, printer=printer, product=product, qty_planned=3)
        PrintRun.objects.all().delete()  # as before #100: batches without runs, with their flat rate
        PrintBatch.objects.filter(pk=done.pk).update(electricity_rate=Decimal("8.00"))
        cost_before = services.batch_cost(done)
        migration = importlib.import_module("apps.production.migrations.0007_backfill_runs")
        migration.forwards(django_apps, None)
        migration.forwards(django_apps, None)  # runs once per batch
        run = PrintRun.objects.get()
        self.assertEqual((run.batch_id, run.status, run.outcome, run.started_at, run.ended_at),
                         (done.pk, "qc_done", "finished", done.started_at, done.ended_at))
        self.assertEqual(run.tariff["slots"][0]["rate_per_kwh"], "8.00")
        self.assertEqual(run.usages.get().grams_used, Decimal("90.00"))
        line = run.lines.get()
        self.assertEqual((line.implicit, line.qty_printed, line.qty_good, line.qty_rejected), (True, 9, 8, 1))
        self.assertEqual(services.batch_cost(PrintBatch.objects.get(pk=done.pk)), cost_before)
        self.assertFalse(PrintRun.objects.filter(batch=planned).exists())

    def test_backfill_of_printing_cancelled_printed_and_parts_batches(self):
        owner = make_user("owner")
        product, spool = make_product(), make_spool()
        parts_product = make_product("DINO-01", name="Dino")
        catalog.create_part(actor=owner, product_id=parts_product.pk, name="Leg", qty_per_product=4)
        p1, p2, p3, p4 = (make_printer(f"A1-1{i}") for i in range(4))

        def started(printer, prod=product):
            b = services.plan_batch(actor=owner, printer=printer, product=prod, qty_planned=4)
            return services.start_batch(actor=owner, batch_id=b.pk)

        printing = started(p1)
        cancelled = started(p2)
        services.cancel_batch(actor=owner, batch_id=cancelled.pk)
        printed = started(p3)
        services.finish_batch(actor=owner, batch_id=printed.pk, ended_at=printed.started_at + timedelta(hours=1),
                              spools=[{"spool": spool, "grams_used": Decimal("10")}])
        with_parts = started(p4, parts_product)
        services.finish_batch(actor=owner, batch_id=with_parts.pk, ended_at=with_parts.started_at + timedelta(hours=1),
                              spools=[{"spool": spool, "grams_used": Decimal("10")}])
        PrintBatch.objects.filter(pk=printing.pk).update(electricity_rate=None)
        PrintRun.objects.all().delete()
        importlib.import_module("apps.production.migrations.0007_backfill_runs").forwards(django_apps, None)
        runs = {r.batch_id: r for r in PrintRun.objects.all()}
        self.assertEqual((runs[printing.pk].status, runs[printing.pk].outcome, runs[printing.pk].tariff),
                         ("printing", "", {}))
        self.assertEqual((runs[cancelled.pk].status, runs[cancelled.pk].outcome), ("cancelled", ""))
        line = runs[printed.pk].lines.get()
        self.assertEqual((runs[printed.pk].status, line.qty_printed, line.qty_good), ("printed", 4, 0))
        self.assertEqual(runs[with_parts.pk].lines.count(), 0)


class RunsInTheApiTests(APITestCase):
    def test_batch_answers_carry_runs_and_hide_costs_without_view_costs(self):
        owner = make_user("owner")
        product, printer, spool = make_product(), make_printer(), make_spool()
        batch, _ = finished_batch_lot(owner, product, printer, spool)
        self.client.force_authenticate(owner)
        runs = self.client.get(f"/api/v1/batches/{batch.pk}/").data["runs"]
        self.assertEqual(len(runs), 1)
        self.assertEqual((runs[0]["status"], runs[0]["objects"], runs[0]["filament_cost"]), ("qc_done", [], "81.00"))
        self.assertEqual(runs[0]["lines"][0]["cost"], "82.60")
        maker = make_user("maker", "Production")
        self.client.force_authenticate(maker)
        run = self.client.get(f"/api/v1/batches/{batch.pk}/").data["runs"][0]
        self.assertNotIn("filament_cost", run)
        self.assertNotIn("tariff", run)
        self.assertNotIn("cost", run["lines"][0])

    def test_dashboard_printing_now_reads_runs(self):
        owner = make_user("owner")
        product, printer = make_product(), make_printer()
        batch = services.plan_batch(actor=owner, printer=printer, product=product, qty_planned=5)
        services.start_batch(actor=owner, batch_id=batch.pk)
        self.client.force_authenticate(owner)
        rows = self.client.get("/api/v1/dashboard/").data["printing_now"]
        self.assertEqual([(r["id"], r["batch"], r["printer"], r["product"], r["qty"]) for r in rows],
                         [(batch.pk, batch.batch_no, "A1-01", product.sku, 5)])


class TariffRunTests(TestCase):
    """A run is charged by the time-of-day tariff in force at its start (#98)."""

    def setUp(self):
        import datetime

        from apps.core import tariff as T

        self.owner = make_user("owner")
        self.product, self.spool = make_product(), make_spool()
        self.T, self.dt = T, datetime
        today = timezone.localdate()
        self.kseb = T.create_tariff(actor=self.owner, effective_from=today + datetime.timedelta(days=1), slots=[
            (datetime.time(6), datetime.time(18), "6.00"), (datetime.time(18), datetime.time(22), "9.00"),
            (datetime.time(22), datetime.time(6), "4.00")])

    def run_at(self, start, hours, code):
        printer = make_printer(code)
        batch = services.plan_batch(actor=self.owner, printer=printer, product=self.product, qty_planned=1)
        with self.settings_now(start):
            batch = services.start_batch(actor=self.owner, batch_id=batch.pk)
        services.finish_batch(actor=self.owner, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=hours),
                              spools=[{"spool": self.spool, "grams_used": Decimal("1")}])
        batch.refresh_from_db()
        return batch, PrintRun.objects.get(batch=batch)

    def settings_now(self, moment):
        from unittest import mock

        return mock.patch("django.utils.timezone.now", return_value=moment)

    def ist(self, days, hour):
        from zoneinfo import ZoneInfo

        day = timezone.localdate() + self.dt.timedelta(days=days)
        return self.dt.datetime.combine(day, self.dt.time(hour), tzinfo=ZoneInfo("Asia/Kolkata"))

    def test_an_evening_run_costs_more_than_a_daytime_run(self):
        day, day_run = self.run_at(self.ist(2, 9), 2, "A1-21")
        evening, evening_run = self.run_at(self.ist(2, 18), 2, "A1-22")
        # 100 W: 0.2 kWh at 6.00 by day, at 9.00 in the evening
        self.assertEqual((day.electricity_cost, evening.electricity_cost), (Decimal("1.20"), Decimal("1.80")))
        self.assertEqual(evening_run.electricity_cost, Decimal("1.80"))
        self.assertEqual(evening_run.tariff["tariff_id"], self.kseb.pk)
        self.assertIsNone(evening.electricity_rate)

    def test_a_run_across_the_new_tariffs_first_midnight_keeps_its_start_tariff(self):
        night, run = self.run_at(self.ist(0, 23), 3, "A1-24")  # 23:00 tonight to 02:00 tomorrow
        self.assertEqual(night.electricity_cost, Decimal("2.40"))  # 0.3 kWh at the old 8.00, not 4.00

    def test_a_run_with_a_flat_snapshot_finishes_at_its_own_rate(self):
        printer = make_printer("A1-25")
        batch = services.plan_batch(actor=self.owner, printer=printer, product=self.product, qty_planned=1)
        batch = services.start_batch(actor=self.owner, batch_id=batch.pk)
        PrintRun.objects.filter(batch=batch).update(tariff=self.T.flat_snapshot("7.25"))  # started under #100
        services.finish_batch(actor=self.owner, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=2),
                              spools=[{"spool": self.spool, "grams_used": Decimal("1")}])
        batch.refresh_from_db()
        self.assertEqual(batch.electricity_cost, Decimal("1.45"))

    def test_linking_the_job_keeps_a_flat_snapshot_and_refreshes_a_real_one(self):
        printer = make_printer("A1-26", connection="bambu_lan", host="10.0.0.9", serial_no="SN9")
        bridge = Bridge.objects.create(name="shop2", token_hash="w" * 64)
        start = self.ist(0, 23)
        with self.settings_now(start):
            batch = services.start_batch(actor=self.owner, batch_id=services.plan_batch(
                actor=self.owner, printer=printer, product=self.product, qty_planned=1).pk)
        self.assertEqual(PrintRun.objects.get(batch=batch).tariff["effective_from"], "2000-01-01")
        services.record_statuses(bridge=bridge, reports=[{
            "printer": printer.pk, "state": "printing", "reported_at": start + timedelta(hours=2),
            "job_name": "p", "job_file": "p.3mf", "progress_pct": 1, "layer": None, "total_layers": None,
            "remaining_min": None, "nozzle_temp": None, "bed_temp": None, "error_code": "",
            "estimate_minutes": None, "estimate_grams": {}}])
        run = PrintRun.objects.get(batch=batch)
        self.assertEqual(run.tariff["tariff_id"], self.kseb.pk)  # really started after midnight: the new tariff

    def test_no_tariff_in_force_is_refused(self):
        from apps.core.exceptions import DomainError
        from apps.core.models import ElectricityTariff

        ElectricityTariff.objects.all().delete()
        batch = services.plan_batch(actor=self.owner, printer=make_printer("A1-27"), product=self.product,
                                    qty_planned=1)
        with self.assertRaises(DomainError) as err:
            services.start_batch(actor=self.owner, batch_id=batch.pk)
        self.assertEqual(err.exception.code, "no_tariff")

    def test_a_run_before_the_new_tariff_keeps_the_old_rate(self):
        today, run = self.run_at(self.ist(0, 9), 2, "A1-23")  # today: the seed's flat 8.00 is in force
        self.assertEqual((today.electricity_cost, run.tariff["effective_from"]), (Decimal("1.60"), "2000-01-01"))
