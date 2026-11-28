"""QC per print run (docs/04 "Plan, assign, print", step 4; #108)."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import make_printer, make_user
from apps.inventory.models import StockLot
from apps.production import services
from apps.production.models import PrintRun
from apps.production.tests.test_lithophane_batches import LithophaneBatchFixture
from apps.production.tests.test_runs import DinoFixture


class RunQcTests(DinoFixture, TestCase):
    def printed(self, heads=4, legs=8, outcome="finished", at=0):
        run = self.start(self.a1, self.t0 + timedelta(hours=at))
        return self.finish(run, hours=1, lines=self.lines(heads, legs), outcome=outcome)

    def counts(self, run, head, leg):
        lines = {ln.part.name: ln.pk for ln in run.lines.select_related("part")}
        return [{"line": lines["Head"], "qty_good": head[0], "qty_rejected": head[1]},
                {"line": lines["Leg"], "qty_good": leg[0], "qty_rejected": leg[1]}]

    def test_qc_of_a_multi_line_run(self):
        run = self.printed()
        run = services.qc_run(actor=self.owner, run_id=run.pk, lines=self.counts(run, (3, 1), (8, 0)))
        self.assertEqual(run.status, "qc_done")
        self.assertEqual({ln.part.name: (ln.qty_good, ln.qty_rejected) for ln in run.lines.select_related("part")},
                         {"Head": (3, 1), "Leg": (8, 0)})
        self.assertFalse(StockLot.objects.exists())  # no stock moves at run QC
        row = AuditLog.objects.get(table_name="production_printrun", after_json__status="qc_done")
        head, leg = (run.lines.get(part=self.parts[n]).pk for n in ("Head", "Leg"))
        self.assertEqual(row.after_json["lines"], {str(head): [3, 1], str(leg): [8, 0]})

    def test_bad_counts_are_refused(self):
        run = self.printed()
        head = run.lines.get(part=self.parts["Head"]).pk
        cases = [
            ("qty_mismatch", self.counts(run, (3, 0), (8, 0))),
            ("lines_required", [{"line": head, "qty_good": 4, "qty_rejected": 0}]),
            ("unknown_line", self.counts(run, (4, 0), (8, 0)) + [{"line": 999999, "qty_good": 0, "qty_rejected": 0}]),
            ("duplicate_line", self.counts(run, (4, 0), (8, 0)) + [{"line": head, "qty_good": 4, "qty_rejected": 0}]),
            ("lines_required", None),
        ]
        for code, lines in cases:
            with self.subTest(code), self.assertRaises(DomainError) as err:
                services.qc_run(actor=self.owner, run_id=run.pk, lines=lines)
            self.assertEqual(err.exception.code, code)
        self.assertEqual(PrintRun.objects.get(pk=run.pk).status, "printed")

    def test_only_printed_runs_are_qcd(self):
        running = self.start(self.a2)
        with self.assertRaises(DomainError) as err:
            services.qc_run(actor=self.owner, run_id=running.pk, lines=[])
        self.assertEqual(err.exception.code, "wrong_status")
        waiting = self.printed(at=2)
        PrintRun.objects.filter(pk=waiting.pk).update(status="needs_review")
        with self.assertRaises(DomainError) as err:
            services.qc_run(actor=self.owner, run_id=waiting.pk, lines=self.counts(waiting, (4, 0), (8, 0)))
        self.assertEqual(err.exception.code, "wrong_status")
        done = self.printed(at=4)
        services.qc_run(actor=self.owner, run_id=done.pk, lines=self.counts(done, (4, 0), (8, 0)))
        with self.assertRaises(DomainError) as err:
            services.qc_run(actor=self.owner, run_id=done.pk, lines=self.counts(done, (4, 0), (8, 0)))
        self.assertEqual(err.exception.code, "wrong_status")

    def test_a_failed_or_stopped_run_is_all_rejected(self):
        for i, outcome in enumerate(("failed", "stopped")):
            with self.subTest(outcome):
                run = self.printed(at=4 + i)
                PrintRun.objects.filter(pk=run.pk).update(outcome=outcome)
                with self.assertRaises(DomainError) as err:
                    services.qc_run(actor=self.owner, run_id=run.pk, lines=self.counts(run, (4, 0), (8, 0)))
                self.assertEqual(err.exception.code, "failed_run_all_rejected")
                run = services.qc_run(actor=self.owner, run_id=run.pk)
                self.assertEqual({(ln.qty_good, ln.qty_rejected) for ln in run.lines.all()}, {(0, 4), (0, 8)})
        empty = self.finish(self.start(self.a2, self.t0), hours=1, grams=None, outcome="failed")
        self.assertEqual(services.qc_run(actor=self.owner, run_id=empty.pk, lines=[]).status, "qc_done")

    def test_skipped_pieces_are_not_counted(self):
        run = self.printed()
        run.lines.filter(part=self.parts["Leg"]).update(qty_skipped=2)
        run = services.qc_run(actor=self.owner, run_id=run.pk, lines=self.counts(run, (4, 0), (5, 1)))
        self.assertEqual(run.lines.get(part=self.parts["Leg"]).qty_good, 5)

    def test_runs_of_batch_level_batches_are_qcd_with_their_batch(self):
        old = services.plan_batch(actor=self.owner, printer=make_printer("A1-09"), product=self.dino, qty_planned=1)
        services.start_batch(actor=self.owner, batch_id=old.pk)
        with self.assertRaises(DomainError) as err:
            services.qc_run(actor=self.owner, run_id=PrintRun.objects.get(batch=old).pk, lines=[])
        self.assertEqual(err.exception.code, "batch_level_run")


class LithophaneRunQcTests(LithophaneBatchFixture, TestCase):
    def test_lithophane_runs_are_checked_per_unit(self):
        _, units = self.units(2)
        batch = services.plan_batch(actor=self.owner, product=self.litho, lithophane_units=[u.pk for u in units])
        printer = make_printer("A1-05")
        services.assign_printer(actor=self.owner, printer_id=printer.pk, batch_id=batch.pk)
        from django.utils import timezone

        run = services.start_run(actor=self.owner, batch_id=batch.pk, printer_id=printer.pk,
                                 started_at=timezone.now() - timedelta(hours=1))
        run = services.finish_run(actor=self.owner, run_id=run.pk, ended_at=run.started_at + timedelta(minutes=30),
                                  outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("8")}])
        with self.assertRaises(DomainError) as err:
            services.qc_run(actor=self.owner, run_id=run.pk, lines=[])
        self.assertEqual(err.exception.code, "unit_qc_required")


class RunQcApiTests(DinoFixture, APITestCase):
    def test_qc_over_http_and_roles(self):
        run = self.finish(self.start(self.a1), hours=1, lines=self.lines(1, 4))
        lines = [{"line": ln.pk, "qty_good": ln.qty_printed, "qty_rejected": 0} for ln in run.lines.all()]
        runner = make_user("runner", perms=["production.view_printbatch", "production.run_printbatch"])
        self.client.force_authenticate(runner)
        self.assertEqual(self.client.post(f"/api/v1/runs/{run.pk}/qc/", {"lines": lines}, format="json").status_code,
                         403)
        self.client.force_authenticate(make_user("maker", "Production"))
        res = self.client.post(f"/api/v1/runs/{run.pk}/qc/", {"lines": lines}, format="json")
        self.assertEqual((res.status_code, res.data["status"]), (200, "qc_done"), res.data)
        res = self.client.post(f"/api/v1/runs/{run.pk}/qc/", {"lines": lines}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
