"""Runs follow an assigned printer's bridge reports (docs/04 "Batches follow the printer", P1.8, #106)."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.catalog.models import FilamentSpool, Printer
from apps.core.models import AuditLog
from apps.core.tests.factories import make_printer, make_product, make_spool, make_user
from apps.production import services
from apps.production.models import Bridge, PrintBatch, PrintRun

T0 = timezone.now().replace(microsecond=0) - timedelta(hours=8)


class AutoRunBase(TestCase):
    def setUp(self):
        self.owner = make_user("owner")
        self.bridge = Bridge.objects.create(name="shop", token_hash="a" * 64)
        self.printer = make_printer("A1-01", connection="bambu_lan", host="10.0.0.5", serial_no="SN1")
        self.product = make_product()
        self.spool = make_spool(grams=1000, cost_per_kg="900.00")
        self.batch = services.plan_batch(actor=self.owner, product=self.product, qty_planned=20)
        self.assign(self.batch)

    def assign(self, batch):
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=batch.pk,
                                slot_spools={"1": self.spool.pk})

    def report(self, minutes, state, job="dino plate", progress=0, grams="90.00"):
        services.record_statuses(bridge=self.bridge, reports=[{
            "printer": self.printer.pk, "state": state, "reported_at": T0 + timedelta(minutes=minutes),
            "job_name": job, "job_file": f"{job}.3mf" if job else "", "progress_pct": progress, "layer": None,
            "total_layers": None, "remaining_min": None, "nozzle_temp": None, "bed_temp": None, "error_code": "",
            "estimate_minutes": 120, "estimate_grams": {"1": Decimal(grams)} if grams else {},
            # the plate (read with the estimate): 20 keychains
            "objects": [{"id": str(i), "name": "keychain"} for i in range(20)] if grams else None}])

    def runs(self):
        return list(PrintRun.objects.order_by("id"))


class AutoRunTests(AutoRunBase):
    def test_a_job_on_an_assigned_printer_becomes_a_run_and_ends_by_itself(self):
        self.report(0, "idle", job="")
        self.report(2, "preparing")
        run = PrintRun.objects.get()
        self.assertEqual((run.batch, run.status, run.started_at, run.job_name), (self.batch, "printing",
                         T0 + timedelta(minutes=2), "dino plate"))
        self.assertEqual(Printer.objects.get(pk=self.printer.pk).status, "busy")
        self.assertEqual(PrintBatch.objects.get(pk=self.batch.pk).status, "in_progress")
        self.report(60, "printing", progress=40)
        self.report(122, "finished", progress=100)
        run.refresh_from_db()
        self.assertEqual((run.status, run.outcome, run.finished_by, run.ended_at),
                         ("printed", "finished", "printer", T0 + timedelta(minutes=122)))
        self.assertEqual(run.usages.get().grams_used, Decimal("90.00"))
        self.assertEqual((run.filament_cost, run.electricity_cost), (Decimal("81.00"), Decimal("1.60")))
        self.assertEqual(FilamentSpool.objects.get(pk=self.spool.pk).grams_left, Decimal("910.00"))
        self.assertEqual(Printer.objects.get(pk=self.printer.pk).status, "free")

    def test_two_jobs_in_a_row_make_two_runs(self):
        self.report(0, "printing", job="plate a")
        self.report(60, "finished", job="plate a", progress=100)
        self.report(61, "idle", job="plate a")
        self.report(70, "preparing", job="plate b")
        self.report(130, "finished", job="plate b", progress=100)
        self.assertEqual([(r.job_name, r.status) for r in self.runs()], [("plate a", "printed"), ("plate b", "printed")])

    def test_the_same_file_printed_again_is_a_new_run(self):
        self.report(0, "printing")
        self.report(60, "finished", progress=100)
        self.report(65, "preparing")  # the same plate again
        self.assertEqual([r.status for r in self.runs()], ["printed", "printing"])

    def test_failed_and_stopped_jobs(self):
        self.report(0, "printing")
        self.report(30, "failed", progress=50)
        self.report(40, "printing", job="plate b")
        self.report(50, "printing", job="plate b", progress=25)
        self.report(51, "idle", job="")  # stopped on the printer: idle clears the job
        failed, stopped = self.runs()
        self.assertEqual((failed.outcome, failed.usages.get().grams_used), ("failed", Decimal("45.00")))
        self.assertEqual((stopped.outcome, stopped.usages.get().grams_used), ("stopped", Decimal("22.50")))

    def test_a_late_estimate_finishes_the_run_at_its_end_time(self):
        self.report(0, "printing", grams=None)
        self.report(60, "finished", progress=100, grams=None)
        run = PrintRun.objects.get()
        self.assertEqual((run.status, run.printer_report["pending_reason"]), ("needs_review", "no_estimate"))
        self.assertEqual(Printer.objects.get(pk=self.printer.pk).status, "free")
        self.report(61, "finished", progress=100)
        run.refresh_from_db()
        self.assertEqual((run.status, run.ended_at, run.outcome), ("printed", T0 + timedelta(minutes=60), "finished"))
        self.assertNotIn("pending_reason", run.printer_report)

    def test_an_out_of_order_report_changes_nothing(self):
        self.report(10, "printing")
        self.report(5, "idle", job="")  # older than the stored one: skipped
        self.assertEqual(PrintRun.objects.get().status, "printing")

    def test_reassigning_between_jobs_puts_the_next_run_on_the_new_batch(self):
        self.report(0, "printing", job="plate a")
        self.report(60, "finished", job="plate a", progress=100)
        other = services.plan_batch(actor=self.owner, product=self.product, qty_planned=5)
        self.assign(other)
        self.report(70, "printing", job="plate b")
        self.assertEqual([r.batch_id for r in self.runs()], [self.batch.pk, other.pk])

    def test_no_assignment_no_run_and_a_job_running_at_assignment_is_not_recorded(self):
        services.unassign_printer(actor=self.owner, printer_id=self.printer.pk)
        self.report(0, "printing")
        self.assertFalse(PrintRun.objects.exists())
        self.assign(self.batch)  # assigned while that job runs
        self.report(5, "printing", progress=10)
        self.assertFalse(PrintRun.objects.exists())

    def test_a_manual_run_is_linked_not_doubled(self):
        run = services.start_run(actor=self.owner, batch_id=self.batch.pk, printer_id=self.printer.pk,
                                 started_at=T0)
        self.report(4, "preparing")
        run.refresh_from_db()
        self.assertEqual((PrintRun.objects.count(), run.job_name, run.started_at),
                         (1, "dino plate", T0 + timedelta(minutes=4)))
        self.report(100, "finished", progress=100)
        run.refresh_from_db()
        self.assertEqual((run.status, run.finished_by), ("printed", "printer"))

    def test_a_run_cancelled_by_hand_is_not_recreated(self):
        self.report(0, "printing")
        services.cancel_run(actor=self.owner, run_id=PrintRun.objects.get().pk)
        self.report(10, "printing", progress=10)
        self.assertEqual([r.status for r in self.runs()], ["cancelled"])

    def test_spools_not_matched_waits_for_a_person(self):
        self.report(0, "printing", grams=None)
        run = PrintRun.objects.get()
        run.slot_spools = {}  # nobody said which spool feeds filament 1
        run.save()
        self.report(60, "finished", progress=100)
        run.refresh_from_db()
        self.assertEqual((run.status, run.printer_report["pending_reason"]), ("needs_review", "spools_not_matched"))
        # the finish form confirms it
        services.finish_run(actor=self.owner, run_id=run.pk, ended_at=T0 + timedelta(minutes=60), outcome="finished",
                            spools=[{"spool": self.spool, "grams_used": Decimal("90")}], qty=20)
        run.refresh_from_db()
        self.assertEqual((run.status, run.finished_by), ("printed", "manual"))
        self.assertNotIn("pending_reason", run.printer_report)

    def test_spool_too_low_leaves_nothing_behind(self):
        FilamentSpool.objects.filter(pk=self.spool.pk).update(grams_left=Decimal("10"))
        self.report(0, "printing")
        self.report(60, "finished", progress=100)
        run = PrintRun.objects.get()
        self.assertEqual((run.status, run.printer_report["pending_reason"], run.usages.count()),
                         ("needs_review", "spool_too_low", 0))
        self.assertEqual(FilamentSpool.objects.get(pk=self.spool.pk).grams_left, Decimal("10.00"))

    def test_a_refused_start_is_audited_and_records_nothing(self):
        PrintBatch.objects.filter(pk=self.batch.pk).update(status="closed")
        self.report(0, "printing")
        self.assertFalse(PrintRun.objects.exists())
        row = AuditLog.objects.filter(after_json__run_not_started__isnull=False).get()
        self.assertEqual(row.after_json["run_not_started"], "wrong_status")

    def test_another_job_while_a_run_prints_stops_the_old_one(self):
        self.report(0, "printing", job="plate a", progress=0)
        self.report(30, "printing", job="plate a", progress=40)
        self.report(31, "printing", job="plate b", progress=1)
        a, b = self.runs()
        self.assertEqual((a.status, a.outcome, b.status, b.job_name), ("printed", "stopped", "printing", "plate b"))
        self.assertEqual(a.usages.get().grams_used, Decimal("36.00"))

    def test_the_batch_level_path_still_follows_its_printer(self):
        services.unassign_printer(actor=self.owner, printer_id=self.printer.pk)
        old = services.plan_batch(actor=self.owner, printer=self.printer, product=self.product, qty_planned=3)
        old = services.start_batch(actor=self.owner, batch_id=old.pk, slot_spools={"1": self.spool.pk})
        PrintBatch.objects.filter(pk=old.pk).update(started_at=T0)
        PrintRun.objects.filter(batch=old).update(started_at=T0)
        self.report(2, "printing")
        self.report(60, "finished", progress=100)
        self.assertEqual(PrintBatch.objects.get(pk=old.pk).status, "printed")
        self.assertEqual(PrintRun.objects.filter(batch=old).get().status, "printed")


class AutoRunFollowUps(AutoRunBase):
    """From the #106 review: a waiting run never blocks the next print."""

    def test_a_waiting_run_does_not_lose_the_next_print(self):
        self.report(0, "printing", grams=None)
        self.report(60, "finished", progress=100, grams=None)  # waits: no estimate
        self.report(61, "idle", job="", grams=None)
        self.report(70, "preparing", job="plate b")
        self.report(130, "finished", job="plate b", progress=100)
        self.assertEqual([(r.job_name, r.status) for r in self.runs()],
                         [("dino plate", "needs_review"), ("plate b", "printed")])
        first = self.runs()[0]
        services.finish_run(actor=self.owner, run_id=first.pk, ended_at=T0 + timedelta(minutes=60),
                            outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("90")}], qty=20)
        self.assertEqual(PrintRun.objects.get(pk=first.pk).status, "printed")
        self.assertEqual(Printer.objects.get(pk=self.printer.pk).status, "free")

    def test_another_job_when_the_old_run_cannot_close(self):
        FilamentSpool.objects.filter(pk=self.spool.pk).update(grams_left=Decimal("1"))
        self.report(0, "printing", job="plate a")
        self.report(30, "printing", job="plate a", progress=40)
        self.report(90, "printing", job="plate b", progress=1)
        a, b = self.runs()
        self.assertEqual((a.status, a.printer_report["pending_reason"], b.status), ("needs_review", "spool_too_low",
                                                                                     "printing"))
        self.assertEqual(a.ended_at, T0 + timedelta(minutes=30))  # its last report, not plate b's

    def test_the_job_name_and_file_may_arrive_apart(self):
        services.record_statuses(bridge=self.bridge, reports=[{
            "printer": self.printer.pk, "state": "preparing", "reported_at": T0, "job_name": "dino",
            "job_file": "", "progress_pct": 0, "layer": None, "total_layers": None, "remaining_min": None,
            "nozzle_temp": None, "bed_temp": None, "error_code": "", "estimate_minutes": None, "estimate_grams": {}}])
        self.report(1, "printing", job="dino")  # now with the file too
        run = PrintRun.objects.get()
        self.assertEqual((run.status, run.job_name, run.job_file), ("printing", "dino", "dino.3mf"))

    def test_an_end_from_a_bridge_clock_ahead_is_capped_and_the_next_start_kept(self):
        ahead = timezone.now() + timedelta(minutes=1)
        self.report(0, "printing")
        services.record_statuses(bridge=self.bridge, reports=[{
            "printer": self.printer.pk, "state": "finished", "reported_at": ahead, "job_name": "dino plate",
            "job_file": "dino plate.3mf", "progress_pct": 100, "layer": None, "total_layers": None,
            "remaining_min": None, "nozzle_temp": None, "bed_temp": None, "error_code": "", "estimate_minutes": 120,
            "estimate_grams": {"1": Decimal("90")}}])
        run = PrintRun.objects.get()
        self.assertLessEqual(run.ended_at, timezone.now())
        services.record_statuses(bridge=self.bridge, reports=[{
            "printer": self.printer.pk, "state": "preparing", "reported_at": ahead + timedelta(seconds=30),
            "job_name": "plate b", "job_file": "plate b.3mf", "progress_pct": 0, "layer": None, "total_layers": None,
            "remaining_min": None, "nozzle_temp": None, "bed_temp": None, "error_code": "", "estimate_minutes": None,
            "estimate_grams": {}}])
        self.assertEqual([r.job_name for r in self.runs()], ["dino plate", "plate b"])

    def test_a_printer_unassigned_mid_print_still_ends_its_run(self):
        self.report(0, "printing")
        services.unassign_printer(actor=self.owner, printer_id=self.printer.pk)
        self.report(60, "finished", progress=100)
        self.assertEqual(PrintRun.objects.get().status, "printed")
        self.report(70, "printing", job="plate b")
        self.assertEqual(PrintRun.objects.count(), 1)  # not assigned any more: not recorded

    def test_paused_then_idle_is_stopped(self):
        self.report(0, "printing")
        self.report(20, "paused", progress=30)
        self.report(25, "idle", job="")
        run = PrintRun.objects.get()
        self.assertEqual((run.outcome, run.usages.get().grams_used), ("stopped", Decimal("27.00")))

    def test_two_filaments_map_to_two_spools(self):
        other = make_spool(grams=500)
        services.assign_printer(actor=self.owner, printer_id=self.printer.pk, batch_id=self.batch.pk,
                                slot_spools={"1": self.spool.pk, "2": other.pk})
        services.record_statuses(bridge=self.bridge, reports=[{
            "printer": self.printer.pk, "state": "printing", "reported_at": T0, "job_name": "two", "job_file": "two.3mf",
            "progress_pct": 0, "layer": None, "total_layers": None, "remaining_min": None, "nozzle_temp": None,
            "bed_temp": None, "error_code": "", "estimate_minutes": 60,
            "estimate_grams": {"1": Decimal("40"), "2": Decimal("10")}}])
        services.record_statuses(bridge=self.bridge, reports=[{
            "printer": self.printer.pk, "state": "finished", "reported_at": T0 + timedelta(minutes=60),
            "job_name": "two", "job_file": "two.3mf", "progress_pct": 100, "layer": None, "total_layers": None,
            "remaining_min": None, "nozzle_temp": None, "bed_temp": None, "error_code": "", "estimate_minutes": 60,
            "estimate_grams": {"1": Decimal("40"), "2": Decimal("10")}}])
        run = PrintRun.objects.get()
        self.assertEqual(sorted(run.usages.values_list("spool", "grams_used")),
                         sorted([(self.spool.pk, Decimal("40.00")), (other.pk, Decimal("10.00"))]))
