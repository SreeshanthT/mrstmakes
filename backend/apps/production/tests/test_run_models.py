"""Print run tables and their database checks (docs/05, P1.8)."""
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from apps.catalog import services as catalog
from apps.core.tests.factories import make_printer, make_product, make_spool, make_user
from apps.production.models import PrintBatch, PrinterAssignment, PrintRun, PrintRunLine, PrintRunSpoolUsage


class RunModelTests(TestCase):
    def setUp(self):
        self.actor = make_user("maker", "Production")
        self.product = make_product("DINO-01", name="Dino")
        self.leg = catalog.create_part(actor=self.actor, product_id=self.product.pk, name="Leg", qty_per_product=4)
        self.printer = make_printer()
        self.batch = PrintBatch.objects.create(batch_no="MSM-20261128-01", product=self.product, qty_planned=10)
        self.now = timezone.now()

    def make_run(self, **kw):
        return PrintRun.objects.create(batch=self.batch, printer=kw.pop("printer", self.printer),
                                       started_at=kw.pop("started_at", self.now), **kw)

    def refused(self, make):
        with self.assertRaises(IntegrityError), transaction.atomic():
            make()

    def test_a_batch_without_a_printer_has_runs_lines_and_usage(self):
        self.assertIsNone(self.batch.printer)
        PrinterAssignment.objects.create(printer=self.printer, batch=self.batch, slot_spools={"1": 3})
        run = self.make_run(job_name="dino plate", objects_on_plate=[{"id": "1", "name": "Leg"}])
        PrintRunLine.objects.create(run=run, part=self.leg, object_name="Leg", qty_printed=4, qty_skipped=1,
                                    qty_good=2, qty_rejected=1, cost=Decimal("10"), unit_cost=Decimal("2.5"))
        PrintRunSpoolUsage.objects.create(run=run, spool=make_spool(), grams_used=Decimal("20"))
        run.refresh_from_db()
        self.assertEqual((run.status, run.outcome, run.objects_on_plate[0]["name"]), ("printing", "", "Leg"))
        self.assertEqual(self.printer.assignment.batch, self.batch)

    def test_new_batch_statuses_are_allowed(self):
        for status in ("in_progress", "closed"):
            self.batch.status = status
            self.batch.save()
        self.batch.status = "done"
        self.refused(self.batch.save)

    def test_run_checks(self):
        self.refused(lambda: self.make_run(status="lost"))
        self.refused(lambda: self.make_run(outcome="exploded"))
        self.refused(lambda: self.make_run(ended_at=self.now - timedelta(minutes=1)))
        self.refused(lambda: self.make_run(filament_cost=Decimal("-1")))
        self.refused(lambda: self.make_run(outcome="failed"))  # a printing run has no outcome yet
        self.make_run(status="printed", outcome="failed")

    def test_one_printing_run_per_printer(self):
        self.make_run()
        self.refused(lambda: self.make_run())
        self.make_run(status="needs_review")  # only one may be printing
        self.make_run(printer=make_printer("A1-02"))  # another printer is fine

    def test_one_assignment_per_printer(self):
        PrinterAssignment.objects.create(printer=self.printer, batch=self.batch)
        other = PrintBatch.objects.create(batch_no="MSM-20261128-02", product=self.product, qty_planned=1)
        self.refused(lambda: PrinterAssignment.objects.create(printer=self.printer, batch=other))

    def test_line_checks(self):
        run = self.make_run()

        def line(**kw):
            return lambda: PrintRunLine.objects.create(run=run, **{"part": self.leg, "qty_printed": 4, **kw})

        self.refused(line(qty_skipped=5))
        self.refused(line(qty_skipped=1, qty_good=3, qty_rejected=1))  # 4 printed, 1 skipped: QC at most 3
        self.refused(line(implicit=True))  # an implicit line has no part
        self.refused(line(cost=Decimal("-1")))
        line(qty_skipped=1, qty_good=2, qty_rejected=1)()
        line(part=None, implicit=True, qty_good=4)()

    def test_usage_checks(self):
        run, spool = self.make_run(), make_spool()
        self.refused(lambda: PrintRunSpoolUsage.objects.create(run=run, spool=spool, grams_used=0))
        PrintRunSpoolUsage.objects.create(run=run, spool=spool, grams_used=1)
        self.refused(lambda: PrintRunSpoolUsage.objects.create(run=run, spool=spool, grams_used=1))
