from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.catalog.models import Printer
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.production import services
from apps.production.models import PrintRun

# issue #64 example: (30,000 + 6,000 parts - 6,000 resale) / 5,000 h = 6.0000 per print hour
A1_COSTS = {"purchase_cost": Decimal("30000"), "parts_budget": Decimal("6000"), "resale_value": Decimal("6000"),
            "life_hours": 5000}


class PrinterWearTests(TestCase):
    def setUp(self):
        self.user, self.product, self.spool = make_user(), make_product(), make_spool()

    def test_rate_per_hour(self):
        self.assertEqual(make_printer(**A1_COSTS).wear_rate_per_hour(), Decimal("6.0000"))
        self.assertEqual(make_printer("A1-02").wear_rate_per_hour(), Decimal("0.0000"))  # no figures entered yet

    def test_two_hour_run_carries_wear_into_unit_cost(self):
        batch, lot = finished_batch_lot(self.user, self.product, make_printer(**A1_COSTS), self.spool, qty=9, good=9)
        run = batch.runs.get()
        self.assertEqual(run.wear_rate, Decimal("6.0000"))
        self.assertEqual(run.wear_cost, Decimal("12.00"))  # 2 h x 6.00
        # (81.00 filament + 1.60 electricity + 12.00 wear) / 9 = 10.51, was 9.18 without wear
        self.assertEqual(lot.unit_cost, Decimal("10.51"))
        self.assertEqual(services.batch_cost(batch), Decimal("94.60"))

    def test_rejects_pay_their_wear_too(self):
        batch, lot = finished_batch_lot(self.user, self.product, make_printer(**A1_COSTS), self.spool, qty=9, good=8)
        self.assertEqual(lot.unit_cost, Decimal("10.51"))  # a piece's cost
        self.assertEqual(batch.cost_per_good_unit, Decimal("11.82"))  # + the reject's 10.51 over 8

    def test_zero_cost_printer_keeps_todays_cost(self):
        batch, lot = finished_batch_lot(self.user, self.product, make_printer(), self.spool, qty=9, good=9)
        self.assertEqual(batch.runs.get().wear_cost, Decimal("0.00"))
        self.assertEqual(lot.unit_cost, Decimal("9.18"))

    def start(self, printer, qty=9):
        batch = services.plan_batch(actor=self.user, product=self.product, qty_planned=qty)
        services.assign_printer(actor=self.user, printer_id=printer.pk, batch_id=batch.pk)
        return services.start_run(actor=self.user, batch_id=batch.pk, printer_id=printer.pk,
                                  started_at=timezone.now() - timedelta(hours=3))

    def test_rate_is_fixed_when_the_run_starts(self):
        printer = make_printer(**A1_COSTS)
        run = self.start(printer)
        Printer.objects.filter(pk=printer.pk).update(purchase_cost=Decimal("90000"))  # edited mid-print
        run = services.finish_run(actor=self.user, run_id=run.pk, ended_at=run.started_at + timedelta(hours=2),
                                  outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("90")}], qty=9)
        self.assertEqual(run.wear_cost, Decimal("12.00"))

    def test_extreme_figures_fit_the_rate_column(self):
        # a typo like 1 life hour must not overflow numeric(16,4) on PostgreSQL
        printer = make_printer(purchase_cost=Decimal("9999999999.99"), parts_budget=Decimal("9999999999.99"),
                               life_hours=1)
        run = self.start(printer, qty=1)
        run.refresh_from_db()
        self.assertEqual(run.wear_rate, Decimal("19999999999.9800"))

    def test_run_without_a_wear_rate_gets_none(self):
        run = self.start(make_printer(**A1_COSTS), qty=1)
        PrintRun.objects.filter(pk=run.pk).update(wear_rate=None)  # as for a run backfilled from before wear
        run = services.finish_run(actor=self.user, run_id=run.pk, ended_at=run.started_at + timedelta(hours=3),
                                  outcome="finished", spools=[{"spool": self.spool, "grams_used": Decimal("10")}], qty=1)
        self.assertEqual(run.wear_cost, Decimal("0.00"))
