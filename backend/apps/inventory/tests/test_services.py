from django.db import IntegrityError, transaction
from django.test import TestCase

from apps.core.exceptions import DomainError
from apps.core.tests.factories import (
    finished_batch_lot, make_order_item, make_printer, make_product, make_spool, make_user,
)
from apps.inventory import services
from apps.inventory.models import StockLot, StockMovement


class LedgerTests(TestCase):
    def setUp(self):
        self.user = make_user()
        self.product = make_product()
        self.printer, self.spool = make_printer(), make_spool()
        self.batch, self.lot = finished_batch_lot(self.user, self.product, self.printer, self.spool, qty=9, good=9)

    def test_reserve_ship_and_cache_matches_ledger(self):
        item = make_order_item(self.product, qty=4)
        services.reserve(actor=self.user, order_item=item)
        self.lot.refresh_from_db()
        self.assertEqual((self.lot.on_hand, self.lot.reserved, self.lot.available), (9, 4, 5))
        cost = services.ship_out(actor=self.user, order_item=item)
        self.lot.refresh_from_db()
        self.assertEqual((self.lot.on_hand, self.lot.reserved), (5, 0))
        self.assertEqual(str(cost), "9.18")
        self.assertEqual(services.find_mismatches(), [])

    def test_oldest_lot_first_and_split(self):
        second_batch, second_lot = finished_batch_lot(self.user, self.product, self.printer, self.spool, qty=3, good=3)
        item = make_order_item(self.product, qty=10)
        made = services.reserve(actor=self.user, order_item=item)
        self.assertEqual([(r.lot_id, r.qty) for r in made], [(self.lot.pk, 9), (second_lot.pk, 1)])

    def test_short_stock_reserves_nothing(self):
        item = make_order_item(self.product, qty=20)
        with self.assertRaises(DomainError) as ctx:
            services.reserve(actor=self.user, order_item=item)
        self.assertEqual(ctx.exception.code, "insufficient_stock")
        self.assertEqual(ctx.exception.fields["shortfall"], 11)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.reserved, 0)
        self.assertFalse(StockMovement.objects.filter(movement_type="reserve").exists())

    def test_release_on_cancel(self):
        item = make_order_item(self.product, qty=4)
        services.reserve(actor=self.user, order_item=item)
        self.assertEqual(services.release(actor=self.user, order_item=item), 4)
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.reserved, 0)
        self.assertEqual(services.find_mismatches(), [])

    def test_adjust_needs_reason_and_respects_reservations(self):
        item = make_order_item(self.product, qty=4)
        services.reserve(actor=self.user, order_item=item)
        with self.assertRaises(DomainError) as ctx:
            services.adjust(actor=self.user, lot=self.lot, qty=-1, reason="  ")
        self.assertEqual(ctx.exception.code, "reason_required")
        with self.assertRaises(DomainError) as ctx:
            services.adjust(actor=self.user, lot=self.lot, qty=-6, reason="broken in box")
        self.assertEqual(ctx.exception.code, "below_reserved")
        services.adjust(actor=self.user, lot=self.lot, qty=-5, reason="broken in box")
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.on_hand, 4)
        self.assertEqual(services.find_mismatches(), [])

    def test_return_in_restocks(self):
        item = make_order_item(self.product, qty=2)
        services.reserve(actor=self.user, order_item=item)
        services.ship_out(actor=self.user, order_item=item)
        services.return_in(actor=self.user, order_item=item, lot=self.lot, qty=1, reason="RTO inspected ok")
        self.lot.refresh_from_db()
        self.assertEqual(self.lot.on_hand, 8)
        self.assertEqual(services.find_mismatches(), [])

    def test_database_refuses_reserved_above_on_hand(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            StockLot.objects.filter(pk=self.lot.pk).update(reserved=99)
