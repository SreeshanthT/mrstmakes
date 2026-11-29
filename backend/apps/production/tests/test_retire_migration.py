"""production/0011: batches planned on one printer move onto the run path before their columns go (#119)."""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

BEFORE = [("production", "0010_batch_unit_cost")]
AFTER = [("production", "0011_retire_batch_path")]


class RetireBatchPathMigrationTests(TransactionTestCase):
    # every app, so nothing is left out of the flush; setting it also skips post_migrate on the flush, where the
    # role sync would run before every app's permissions exist again
    available_apps = list(settings.INSTALLED_APPS)

    def setUp(self):
        executor = MigrationExecutor(connection)
        executor.migrate(BEFORE)
        apps = executor.loader.project_state(BEFORE).apps
        self.Batch = apps.get_model("production", "PrintBatch")
        self.Run = apps.get_model("production", "PrintRun")
        self.Line = apps.get_model("production", "PrintRunLine")
        Product = apps.get_model("catalog", "Product")
        Printer = apps.get_model("catalog", "Printer")
        Part = apps.get_model("catalog", "ProductPart")
        self.dino = Product.objects.create(sku="DINO-01", name="Dino", category="toy")
        self.cube = Product.objects.create(sku="CUBE-01", name="Cube", category="toy")
        Part.objects.create(product=self.dino, name="Head", qty_per_product=1)
        self.printers = [Printer.objects.create(code=f"A1-0{i}", name="A1", avg_watts=100) for i in range(1, 6)]
        self.t0 = timezone.now() - timedelta(days=1)

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def batch(self, no, status, printer, product=None, **kw):
        return self.Batch.objects.create(batch_no=no, status=status, printer=printer, product=product or self.cube,
                                         qty_planned=kw.pop("qty_planned", 4), started_at=self.t0, **kw)

    def make_run(self, batch, status, **kw):
        ended = None if status == "printing" else self.t0 + timedelta(hours=2)
        return self.Run.objects.create(batch=batch, printer=batch.printer, status=status, started_at=self.t0,
                                       ended_at=kw.pop("ended_at", ended), outcome=kw.pop("outcome", "" if status == "printing" else "finished"),
                                       **kw)

    def migrate(self):
        executor = MigrationExecutor(connection)
        executor.migrate(AFTER)
        apps = executor.loader.project_state(AFTER).apps
        return apps

    def test_every_old_status_moves_onto_runs(self):
        p1, p2, p3, p4, p5 = self.printers
        self.Batch.objects.create(batch_no="B-1", status="planned", printer=p1, product=self.cube, qty_planned=2)
        printing = self.batch("B-2", "printing", p2, slot_spools={"1": 7}, printer_report={
            "ended_at": (self.t0 + timedelta(hours=1)).isoformat(), "state": "failed", "pending_reason": "spool_too_low"})
        waiting = self.make_run(printing, "printing")
        printed_parts = self.batch("B-3", "printed", p3, product=self.dino)
        no_lines = self.make_run(printed_parts, "printed")
        done = self.batch("B-4", "qc_done", p4, qty_good=3, qty_rejected=1, filament_cost=Decimal("30.00"),
                          electricity_cost=Decimal("1.00"), wear_cost=Decimal("2.00"))
        done_run = self.make_run(done, "qc_done")
        self.Line.objects.create(run=done_run, implicit=True, qty_printed=4, qty_good=3, qty_rejected=1,
                                 cost=Decimal("33.00"), unit_cost=Decimal("8.25"))
        done_parts = self.batch("B-5", "qc_done", p5, product=self.dino, qty_good=2, qty_rejected=2,
                                filament_cost=Decimal("40.00"))
        done_parts_run = self.make_run(done_parts, "qc_done")

        apps = self.migrate()
        Batch, Run, Line = (apps.get_model("production", m) for m in ("PrintBatch", "PrintRun", "PrintRunLine"))
        Assignment = apps.get_model("production", "PrinterAssignment")
        status = dict(Batch.objects.values_list("batch_no", "status"))
        self.assertEqual(status, {"B-1": "planned", "B-2": "in_progress", "B-3": "in_progress", "B-4": "closed",
                                  "B-5": "closed"})
        self.assertFalse(Batch.objects.filter(printer__isnull=False).exists())
        # printing: its printer now prints for it, and the waiting run went to review at the printer's end
        assignment = Assignment.objects.get(printer_id=p2.pk)
        self.assertEqual((assignment.batch_id, assignment.slot_spools), (printing.pk, {"1": 7}))
        waiting = Run.objects.get(pk=waiting.pk)
        self.assertEqual((waiting.status, waiting.outcome, waiting.ended_at), ("needs_review", "failed",
                                                                              self.t0 + timedelta(hours=1)))
        self.assertEqual(waiting.printer_report["pending_reason"], "spool_too_low")
        # printed, with parts: a person enters the pieces
        no_lines = Run.objects.get(pk=no_lines.pk)
        self.assertEqual((no_lines.status, no_lines.printer_report["pending_reason"]), ("needs_review", "no_objects"))
        # QC'd: closed at batch cost / good, the lines kept
        self.assertEqual(Batch.objects.get(pk=done.pk).cost_per_good_unit, Decimal("11.00"))  # 33.00 / 3
        self.assertEqual(Line.objects.filter(run_id=done_run.pk).count(), 1)
        # QC'd, with parts and no lines: one implicit line with the batch's counts, so its rejects are waste
        line = Line.objects.get(run_id=done_parts_run.pk)
        self.assertEqual((line.implicit, line.qty_printed, line.qty_good, line.qty_rejected, line.unit_cost),
                         (True, 4, 2, 2, Decimal("10.00")))
        self.assertEqual(Assignment.objects.count(), 1)
