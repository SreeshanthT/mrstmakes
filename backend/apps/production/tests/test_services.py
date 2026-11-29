from decimal import Decimal

from django.test import TestCase

from apps.catalog.models import Printer
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import (
    finished_batch_lot, make_printer, make_product, make_spool, make_user,
)
from apps.production import services
from apps.production.models import PrintBatch


class BatchFlowTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product, self.printer, self.spool = make_product(), make_printer(), make_spool()

    def test_batch_number_format(self):
        batch = services.plan_batch(actor=self.user, product=self.product, qty_planned=9)
        self.assertRegex(batch.batch_no, r"^MSM-\d{8}-01$")
        second = services.plan_batch(actor=self.user, product=self.product, qty_planned=3)
        self.assertTrue(second.batch_no.endswith("-02"))

    def test_full_flow_costs_and_stock(self):
        batch, lot = finished_batch_lot(self.user, self.product, self.printer, self.spool, qty=9, good=9)
        run = batch.runs.get()
        # 2 h x 100 W = 0.2 kWh x 8.00 = 1.60; 90 g of 900/kg = 81.00
        self.assertEqual(run.electricity_cost, Decimal("1.60"))
        self.assertEqual(run.filament_cost, Decimal("81.00"))
        self.assertEqual(services.batch_cost(batch), Decimal("82.60"))
        self.assertEqual(lot.on_hand, 9)
        self.assertEqual(lot.unit_cost, Decimal("9.18"))  # 82.60 / 9
        self.assertEqual(batch.status, PrintBatch.Status.CLOSED)
        self.spool.refresh_from_db()
        self.assertEqual(self.spool.grams_left, Decimal("910.00"))
        self.printer.refresh_from_db()
        self.assertEqual(self.printer.status, Printer.Status.FREE)

    def test_rejects_are_paid_by_good_units_and_not_stocked(self):
        batch, lot = finished_batch_lot(self.user, self.product, self.printer, self.spool, qty=9, good=8)
        self.assertEqual(lot.on_hand, 8)
        self.assertEqual(lot.unit_cost, Decimal("9.18"))  # the lot is at the product cost (docs/05)
        # the price pays for the waste: 9.18 a piece + 9.18 of waste over 8
        self.assertEqual(batch.cost_per_good_unit, Decimal("10.33"))

    def test_cancel_unassigns_and_audit_written(self):
        batch = services.plan_batch(actor=self.user, product=self.product, qty_planned=1)
        services.assign_printer(actor=self.user, printer_id=self.printer.pk, batch_id=batch.pk)
        services.cancel_batch(actor=self.user, batch_id=batch.pk)
        self.assertEqual(PrintBatch.objects.get(pk=batch.pk).status, "cancelled")
        self.assertFalse(batch.assignments.exists())
        self.assertTrue(AuditLog.objects.filter(table_name="production_printbatch", row_id=str(batch.pk)).exists())

    def test_counted_qc_is_gone(self):
        batch = services.plan_batch(actor=self.user, product=self.product, qty_planned=1)
        with self.assertRaises(DomainError) as ctx:
            services.qc_batch(actor=self.user, batch_id=batch.pk, rejected_units=[])
        self.assertEqual(ctx.exception.code, "close_required")


class BatchNumberTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product = make_product()

    def plan(self):
        return services.plan_batch(actor=self.user, product=self.product, qty_planned=1)

    def prefix(self):
        from django.utils import timezone

        return f"MSM-{timezone.localdate():%Y%m%d}-"

    def test_clash_picks_the_following_number(self):
        from unittest import mock

        first = self.plan()
        self.assertEqual(first.batch_no, f"{self.prefix()}01")
        # a concurrent request saved -02 between our read and our insert
        PrintBatch.objects.create(batch_no=f"{self.prefix()}02", product=self.product, qty_planned=1)
        real = services.next_batch_no
        calls = iter([lambda: f"{self.prefix()}02", real])  # stale read first, then the real function
        with mock.patch.object(services, "next_batch_no", side_effect=lambda: next(calls)()):
            batch = self.plan()
        self.assertEqual(batch.batch_no, f"{self.prefix()}03")

    def test_follows_the_highest_number_not_the_count(self):
        PrintBatch.objects.create(batch_no=f"{self.prefix()}07", product=self.product, qty_planned=1)
        self.assertEqual(self.plan().batch_no, f"{self.prefix()}08")

    def test_old_printer_numbers_are_counted_apart(self):
        PrintBatch.objects.create(batch_no=f"{self.prefix()}P1-05", product=self.product, qty_planned=1)
        self.assertEqual(self.plan().batch_no, f"{self.prefix()}01")

    def test_numbers_restart_per_day(self):
        from datetime import timedelta
        from unittest import mock

        from django.utils import timezone

        self.plan()
        self.plan()
        tomorrow = timezone.localdate() + timedelta(days=1)
        with mock.patch("apps.production.services.timezone.localdate", return_value=tomorrow):
            self.assertEqual(self.plan().batch_no, f"MSM-{tomorrow:%Y%m%d}-01")

    def test_other_integrity_errors_are_not_retried(self):
        with self.assertRaises(DomainError) as ctx:
            services.plan_batch(actor=self.user, product=self.product, qty_planned=-1)
        self.assertEqual(ctx.exception.code, "qty_required")

    def test_gives_up_after_retries(self):
        from unittest import mock

        taken = self.plan().batch_no
        with mock.patch.object(services, "next_batch_no", return_value=taken):
            with self.assertRaises(DomainError) as ctx:
                self.plan()
        self.assertEqual(ctx.exception.code, "batch_no_unavailable")
        self.assertEqual(PrintBatch.objects.count(), 1)
