from datetime import timedelta
from decimal import Decimal

from django.test import TestCase

from apps.catalog.models import Printer
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import (
    finished_batch_lot, make_printer, make_product, make_spool, make_user,
)
from apps.inventory.models import StockLot
from apps.production import services
from apps.production.models import PrintBatch


class BatchFlowTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product, self.printer, self.spool = make_product(), make_printer(), make_spool()

    def test_batch_number_format(self):
        batch = services.plan_batch(actor=self.user, printer=self.printer, product=self.product, qty_planned=9)
        self.assertRegex(batch.batch_no, rf"^MSM-\d{{8}}-P{self.printer.pk}-01$")
        second = services.plan_batch(actor=self.user, printer=self.printer, product=self.product, qty_planned=3)
        self.assertTrue(second.batch_no.endswith("-02"))

    def test_full_flow_costs_and_stock(self):
        batch, lot = finished_batch_lot(self.user, self.product, self.printer, self.spool, qty=9, good=9)
        # 2 h x 100 W = 0.2 kWh x 8.00 = 1.60; 90 g of 900/kg = 81.00
        self.assertEqual(batch.electricity_cost, Decimal("1.60"))
        self.assertEqual(batch.filament_cost, Decimal("81.00"))
        self.assertEqual(lot.on_hand, 9)
        self.assertEqual(lot.unit_cost, Decimal("9.18"))  # 82.60 / 9
        self.spool.refresh_from_db()
        self.assertEqual(self.spool.grams_left, Decimal("910.00"))
        self.printer.refresh_from_db()
        self.assertEqual(self.printer.status, Printer.Status.FREE)

    def test_rejects_are_paid_by_good_units_and_not_stocked(self):
        batch, lot = finished_batch_lot(self.user, self.product, self.printer, self.spool, qty=9, good=8)
        self.assertEqual(lot.on_hand, 8)
        self.assertEqual(lot.unit_cost, Decimal("10.33"))  # 82.60 / 8

    def test_printer_busy_blocks_second_start(self):
        first = services.plan_batch(actor=self.user, printer=self.printer, product=self.product, qty_planned=1)
        second = services.plan_batch(actor=self.user, printer=self.printer, product=self.product, qty_planned=1)
        services.start_batch(actor=self.user, batch_id=first.pk)
        with self.assertRaises(DomainError) as ctx:
            services.start_batch(actor=self.user, batch_id=second.pk)
        self.assertEqual(ctx.exception.code, "printer_not_free")

    def test_qc_must_match_plate(self):
        batch = services.plan_batch(actor=self.user, printer=self.printer, product=self.product, qty_planned=9)
        batch = services.start_batch(actor=self.user, batch_id=batch.pk)
        services.finish_batch(
            actor=self.user, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=1),
            spools=[{"spool": self.spool, "grams_used": Decimal("50")}],
        )
        with self.assertRaises(DomainError) as ctx:
            services.qc_batch(actor=self.user, batch_id=batch.pk, qty_good=5, qty_rejected=1)
        self.assertEqual(ctx.exception.code, "qty_mismatch")
        self.assertEqual(StockLot.objects.count(), 0)  # nothing became stock

    def test_wrong_status_and_low_spool(self):
        batch = services.plan_batch(actor=self.user, printer=self.printer, product=self.product, qty_planned=1)
        with self.assertRaises(DomainError) as ctx:
            services.qc_batch(actor=self.user, batch_id=batch.pk, qty_good=1, qty_rejected=0)
        self.assertEqual(ctx.exception.code, "wrong_status")
        batch = services.start_batch(actor=self.user, batch_id=batch.pk)
        with self.assertRaises(DomainError) as ctx:
            services.finish_batch(
                actor=self.user, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=1),
                spools=[{"spool": self.spool, "grams_used": Decimal("5000")}],
            )
        self.assertEqual(ctx.exception.code, "spool_too_low")

    def test_cancel_frees_printer_and_audit_written(self):
        batch = services.plan_batch(actor=self.user, printer=self.printer, product=self.product, qty_planned=1)
        services.start_batch(actor=self.user, batch_id=batch.pk)
        services.cancel_batch(actor=self.user, batch_id=batch.pk)
        self.printer.refresh_from_db()
        self.assertEqual(self.printer.status, "free")
        self.assertEqual(PrintBatch.objects.get(pk=batch.pk).status, "cancelled")
        self.assertTrue(AuditLog.objects.filter(table_name="production_printbatch", row_id=str(batch.pk)).exists())


class BatchNumberTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product, self.printer = make_product(), make_printer()

    def plan(self, printer=None):
        return services.plan_batch(actor=self.user, printer=printer or self.printer, product=self.product,
                                   qty_planned=1)

    def prefix(self, printer=None):
        from django.utils import timezone

        return f"MSM-{timezone.localdate():%Y%m%d}-P{(printer or self.printer).pk}-"

    def test_clash_picks_the_following_number(self):
        from unittest import mock

        first = self.plan()
        self.assertEqual(first.batch_no, f"{self.prefix()}01")
        # a concurrent request saved -02 between our read and our insert
        PrintBatch.objects.create(batch_no=f"{self.prefix()}02", printer=self.printer, product=self.product,
                                  qty_planned=1)
        real = services.next_batch_no
        calls = iter([lambda printer: f"{self.prefix()}02", real])  # stale read first, then the real function
        with mock.patch.object(services, "next_batch_no", side_effect=lambda printer: next(calls)(printer)):
            batch = self.plan()
        self.assertEqual(batch.batch_no, f"{self.prefix()}03")

    def test_follows_the_highest_number_not_the_count(self):
        PrintBatch.objects.create(batch_no=f"{self.prefix()}07", printer=self.printer, product=self.product,
                                  qty_planned=1)
        self.assertEqual(self.plan().batch_no, f"{self.prefix()}08")

    def test_numbers_restart_per_printer(self):
        other = make_printer("A1-02")
        self.plan()
        self.assertEqual(self.plan(other).batch_no, f"{self.prefix(other)}01")

    def test_numbers_restart_per_day(self):
        from datetime import timedelta
        from unittest import mock

        from django.utils import timezone

        self.plan()
        self.plan()
        tomorrow = timezone.localdate() + timedelta(days=1)
        with mock.patch("apps.production.services.timezone.localdate", return_value=tomorrow):
            self.assertEqual(self.plan().batch_no, f"MSM-{tomorrow:%Y%m%d}-P{self.printer.pk}-01")

    def test_other_integrity_errors_are_not_retried(self):
        with self.assertRaises(DomainError) as ctx:
            services.plan_batch(actor=self.user, printer=self.printer, product=self.product, qty_planned=-1)
        self.assertEqual(ctx.exception.code, "qty_required")

    def test_gives_up_after_retries(self):
        from unittest import mock

        taken = self.plan().batch_no
        with mock.patch.object(services, "next_batch_no", return_value=taken):
            with self.assertRaises(DomainError) as ctx:
                self.plan()
        self.assertEqual(ctx.exception.code, "batch_no_unavailable")
        self.assertEqual(PrintBatch.objects.count(), 1)
