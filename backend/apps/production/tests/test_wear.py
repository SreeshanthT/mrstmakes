from datetime import timedelta
from decimal import Decimal

from django.test import TestCase

from apps.catalog.models import Printer
from apps.core.tests.factories import finished_batch_lot, make_printer, make_product, make_spool, make_user
from apps.production import services
from apps.production.models import PrintBatch

# issue #64 example: (30,000 + 6,000 parts - 6,000 resale) / 5,000 h = 6.0000 per print hour
A1_COSTS = {"purchase_cost": Decimal("30000"), "parts_budget": Decimal("6000"), "resale_value": Decimal("6000"),
            "life_hours": 5000}


class PrinterWearTests(TestCase):
    def setUp(self):
        self.user, self.product, self.spool = make_user(), make_product(), make_spool()

    def test_rate_per_hour(self):
        self.assertEqual(make_printer(**A1_COSTS).wear_rate_per_hour(), Decimal("6.0000"))
        self.assertEqual(make_printer("A1-02").wear_rate_per_hour(), Decimal("0.0000"))  # no figures entered yet

    def test_two_hour_batch_carries_wear_into_unit_cost(self):
        batch, lot = finished_batch_lot(self.user, self.product, make_printer(**A1_COSTS), self.spool, qty=9, good=9)
        self.assertEqual(batch.wear_rate, Decimal("6.0000"))
        self.assertEqual(batch.wear_cost, Decimal("12.00"))  # 2 h x 6.00
        # (81.00 filament + 1.60 electricity + 12.00 wear) / 9 = 10.51, was 9.18 without wear
        self.assertEqual(lot.unit_cost, Decimal("10.51"))
        self.assertEqual(services.batch_cost(batch), Decimal("94.60"))

    def test_rejects_pay_their_wear_too(self):
        _, lot = finished_batch_lot(self.user, self.product, make_printer(**A1_COSTS), self.spool, qty=9, good=8)
        self.assertEqual(lot.unit_cost, Decimal("11.83"))  # 94.60 / 8

    def test_zero_cost_printer_keeps_todays_cost(self):
        batch, lot = finished_batch_lot(self.user, self.product, make_printer(), self.spool, qty=9, good=9)
        self.assertEqual(batch.wear_cost, Decimal("0.00"))
        self.assertEqual(lot.unit_cost, Decimal("9.18"))

    def test_rate_is_fixed_when_the_batch_starts(self):
        printer = make_printer(**A1_COSTS)
        batch = services.plan_batch(actor=self.user, printer=printer, product=self.product, qty_planned=9)
        batch = services.start_batch(actor=self.user, batch_id=batch.pk)
        Printer.objects.filter(pk=printer.pk).update(purchase_cost=Decimal("90000"))  # edited mid-print
        batch = services.finish_batch(
            actor=self.user, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=2),
            spools=[{"spool": self.spool, "grams_used": Decimal("90")}],
        )
        self.assertEqual(batch.wear_cost, Decimal("12.00"))

    def test_extreme_figures_fit_the_rate_column(self):
        # a typo like 1 life hour must not overflow numeric(16,4) on PostgreSQL
        printer = make_printer(purchase_cost=Decimal("9999999999.99"), parts_budget=Decimal("9999999999.99"),
                               life_hours=1)
        batch = services.plan_batch(actor=self.user, printer=printer, product=self.product, qty_planned=1)
        batch = services.start_batch(actor=self.user, batch_id=batch.pk)
        batch.refresh_from_db()
        self.assertEqual(batch.wear_rate, Decimal("19999999999.9800"))

    def test_batch_started_before_wear_tracking_gets_none(self):
        batch = services.plan_batch(actor=self.user, printer=make_printer(**A1_COSTS), product=self.product,
                                    qty_planned=1)
        batch = services.start_batch(actor=self.user, batch_id=batch.pk)
        PrintBatch.objects.filter(pk=batch.pk).update(wear_rate=None)  # as for a batch printing during the deploy
        batch = services.finish_batch(
            actor=self.user, batch_id=batch.pk, ended_at=batch.started_at + timedelta(hours=3),
            spools=[{"spool": self.spool, "grams_used": Decimal("10")}],
        )
        self.assertEqual(batch.wear_cost, Decimal("0.00"))
