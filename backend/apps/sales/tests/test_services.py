from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import make_product, make_user
from apps.sales import services
from apps.sales.models import Channel, ChannelListing, Customer, SalesOrder


class CreateOrderTests(TestCase):
    def setUp(self):
        self.owner = make_user()
        self.amazon = Channel.objects.get(code="amazon")
        self.whatsapp = Channel.objects.get(code="whatsapp")
        self.customer = Customer.objects.create(name="Anu")
        self.dino = make_product("DSK-001", base_price=Decimal("149.00"))
        self.cube = make_product("BRN-002", name="Puzzle cube", base_price=Decimal("299.00"))

    def order(self, channel=None, ref="AMZ-1", items=None, **kw):
        items = items or [{"product": self.dino, "qty": 2, "unit_price": Decimal("150.00"), "gst_rate": Decimal("18")}]
        return services.create_order(
            actor=self.owner, channel=channel or self.amazon, customer=self.customer,
            items=items, channel_order_ref=ref, **kw,
        )

    def test_totals_and_snapshots_for_two_items(self):
        order = self.order(
            items=[
                {"product": self.dino, "qty": 2, "unit_price": Decimal("150.00"), "gst_rate": Decimal("18")},
                {"product": self.cube, "qty": 1, "unit_price": Decimal("99.99"), "gst_rate": Decimal("12")},
            ],
            shipping_fee=Decimal("40"),
        )
        # 300.00 + 99.99 = 399.99; gst 54.00 + 12.00 (11.9988 rounded) = 66.00
        self.assertEqual(order.subtotal, Decimal("399.99"))
        self.assertEqual(order.gst_amount, Decimal("66.00"))
        self.assertEqual(order.total, Decimal("505.99"))
        self.assertEqual(order.status, SalesOrder.Status.NEW)
        items = {i.product.sku: i for i in order.items.all()}
        self.assertEqual((items["DSK-001"].unit_price, items["DSK-001"].gst_rate), (Decimal("150.00"), Decimal("18")))
        self.assertEqual(items["BRN-002"].qty, 1)
        self.assertTrue(AuditLog.objects.filter(table_name="sales_salesorder", row_id=str(order.pk)).exists())

    def test_price_defaults_to_listing_then_base_price(self):
        ChannelListing.objects.create(product=self.dino, channel=self.amazon, price=Decimal("199.00"))
        order = self.order(items=[{"product": self.dino, "qty": 1}, {"product": self.cube, "qty": 1}])
        prices = dict(order.items.values_list("product__sku", "unit_price"))
        self.assertEqual(prices, {"DSK-001": Decimal("199.00"), "BRN-002": Decimal("299.00")})
        self.assertEqual(order.gst_amount, Decimal("0.00"))
        # the snapshot does not follow later price changes
        self.dino.base_price = Decimal("1.00")
        self.dino.save()
        ChannelListing.objects.update(price=Decimal("5.00"))
        self.assertEqual(order.items.get(product=self.dino).unit_price, Decimal("199.00"))

    def test_order_numbers_are_sequential_from_10001(self):
        nos = [self.order(ref=f"AMZ-{i}").order_no for i in range(3)]
        self.assertEqual(nos, ["MST-10001", "MST-10002", "MST-10003"])

    def test_number_follows_highest_existing(self):
        SalesOrder.objects.create(
            order_no="MST-10500", channel=self.amazon, channel_order_ref="OLD", customer=self.customer,
            placed_at=timezone.now(),
        )
        self.assertEqual(self.order().order_no, "MST-10501")

    def test_duplicate_channel_ref_refused(self):
        self.order(ref="AMZ-9")
        with self.assertRaises(DomainError) as ctx:
            self.order(ref="AMZ-9")
        self.assertEqual(ctx.exception.code, "duplicate_order")
        self.assertEqual(SalesOrder.objects.count(), 1)
        # the same ref on another channel is a different order
        self.order(channel=Channel.objects.get(code="flipkart"), ref="AMZ-9")

    def test_inactive_or_deleted_product_refused(self):
        self.cube.active = False
        self.cube.save()
        self.dino.deleted_at = timezone.now()
        self.dino.save()
        for product in (self.cube, self.dino):
            with self.assertRaises(DomainError) as ctx:
                self.order(items=[{"product": product, "qty": 1}])
            self.assertEqual(ctx.exception.code, "product_inactive")
        self.assertFalse(SalesOrder.objects.exists())

    def test_inactive_channel_refused(self):
        self.amazon.active = False
        self.amazon.save()
        with self.assertRaises(DomainError) as ctx:
            self.order()
        self.assertEqual(ctx.exception.code, "channel_inactive")

    def test_whatsapp_without_ref_uses_order_number(self):
        order = self.order(channel=self.whatsapp, ref="")
        self.assertEqual(order.channel_order_ref, order.order_no)

    def test_marketplace_needs_ref(self):
        with self.assertRaises(DomainError) as ctx:
            self.order(ref="  ")
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("channel_order_ref_required", 400))

    def test_inactive_customer_refused(self):
        self.customer.active = False
        self.customer.save()
        with self.assertRaises(DomainError) as ctx:
            self.order()
        self.assertEqual(ctx.exception.code, "customer_inactive")

    def test_too_large_total_refused(self):
        items = [{"product": self.dino, "qty": 10000, "unit_price": Decimal("9999999.00")}]
        with self.assertRaises(DomainError) as ctx:
            self.order(items=items)
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("amount_too_large", 400))

    def test_number_skips_hand_typed_whatsapp_ref(self):
        SalesOrder.objects.create(
            order_no="MST-OLD-1", channel=self.whatsapp, channel_order_ref="MST-10001", customer=self.customer,
            placed_at=timezone.now(),
        )
        order = self.order(channel=self.whatsapp, ref="")
        self.assertEqual((order.order_no, order.channel_order_ref), ("MST-10002", "MST-10002"))


class ConfirmCancelTests(TestCase):
    def setUp(self):
        from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool

        self.owner = make_user()
        self.amazon = Channel.objects.get(code="amazon")
        self.customer = Customer.objects.create(name="Anu")
        self.dino = make_product("DSK-001", base_price=Decimal("149.00"))
        self.cube = make_product("BRN-002", name="Puzzle cube", base_price=Decimal("299.00"))
        printer, spool = make_printer(), make_spool(grams=5000)
        # dino: an older lot of 3 and a newer lot of 9; cube: one lot of 2
        _, self.old_lot = finished_batch_lot(self.owner, self.dino, printer, spool, qty=3, good=3)
        _, self.new_lot = finished_batch_lot(self.owner, self.dino, printer, spool, qty=9, good=9)
        _, self.cube_lot = finished_batch_lot(self.owner, self.cube, printer, spool, qty=2, good=2)
        self.ref = 0

    def order(self, *lines):
        self.ref += 1
        return services.create_order(
            actor=self.owner, channel=self.amazon, customer=self.customer, channel_order_ref=f"AMZ-{self.ref}",
            items=[{"product": p, "qty": q} for p, q in lines],
        )

    def assert_ledger_ok(self):
        from apps.inventory.services import find_mismatches

        self.assertEqual(find_mismatches(), [])

    def test_confirm_reserves_oldest_lot_first_and_order_is_ready(self):
        from apps.inventory.services import available_for

        order = self.order((self.dino, 5), (self.cube, 2))
        order = services.confirm_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(order.status, SalesOrder.Status.READY)
        dino_item = order.items.get(product=self.dino)
        self.assertEqual(
            list(dino_item.reservations.order_by("lot_id").values_list("lot_id", "qty")),
            [(self.old_lot.pk, 3), (self.new_lot.pk, 2)],
        )
        self.assertEqual((available_for(self.dino), available_for(self.cube)), (7, 0))
        statuses = [a.after_json["status"] for a in AuditLog.objects.filter(
            table_name="sales_salesorder", row_id=str(order.pk), action="update").order_by("id")]
        self.assertEqual(statuses, ["confirmed", "ready"])
        self.assert_ledger_ok()

    def test_short_item_refuses_whole_order(self):
        from apps.inventory.models import StockMovement

        order = self.order((self.dino, 5), (self.cube, 4))
        with self.assertRaises(DomainError) as ctx:
            services.confirm_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(ctx.exception.code, "insufficient_stock")
        self.assertEqual(
            ctx.exception.fields["items"],
            [{"order_item_id": order.items.get(product=self.cube).pk, "product_id": self.cube.pk, "sku": "BRN-002",
              "requested": 4, "available": 2, "shortfall": 2}],
        )
        self.assertFalse(StockMovement.objects.filter(movement_type="reserve").exists())
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrder.Status.NEW)
        self.assert_ledger_ok()

    def test_cancel_after_confirm_releases_everything(self):
        from apps.inventory.services import available_for

        before = (available_for(self.dino), available_for(self.cube))
        order = self.order((self.dino, 5), (self.cube, 1))
        services.confirm_order(actor=self.owner, order_id=order.pk)
        order = services.cancel_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(order.status, SalesOrder.Status.CANCELLED)
        self.assertEqual((available_for(self.dino), available_for(self.cube)), before)
        self.assert_ledger_ok()

    def test_two_lines_of_same_product_are_checked_together(self):
        from apps.inventory.models import StockMovement

        # 7 + 7 dino against 12 in stock: each line fits alone, together they are 2 short
        order = SalesOrder.objects.create(
            order_no="MST-20001", channel=self.amazon, channel_order_ref="AMZ-X", customer=self.customer,
            placed_at=timezone.now(),
        )
        from apps.sales.models import OrderItem

        for _ in range(2):
            OrderItem.objects.create(order=order, product=self.dino, qty=7, unit_price=Decimal("149.00"))
        with self.assertRaises(DomainError) as ctx:
            services.confirm_order(actor=self.owner, order_id=order.pk)
        shortfalls = ctx.exception.fields["items"]
        self.assertEqual([(s["available"], s["shortfall"]) for s in shortfalls], [(5, 2)])
        self.assertFalse(StockMovement.objects.filter(movement_type="reserve").exists())
        order.refresh_from_db()
        self.assertEqual(order.status, SalesOrder.Status.NEW)

    def test_cancel_from_in_production_and_ready(self):
        from apps.inventory.services import available_for

        for status in ("in_production", "ready"):
            order = self.order((self.dino, 2))
            services.confirm_order(actor=self.owner, order_id=order.pk)
            SalesOrder.objects.filter(pk=order.pk).update(status=status)
            order = services.cancel_order(actor=self.owner, order_id=order.pk)
            self.assertEqual(order.status, SalesOrder.Status.CANCELLED, status)
            self.assertEqual(available_for(self.dino), 12, status)
        self.assert_ledger_ok()

    def test_cancel_new_order_has_nothing_to_release(self):
        order = services.cancel_order(actor=self.owner, order_id=self.order((self.dino, 1)).pk)
        self.assertEqual(order.status, SalesOrder.Status.CANCELLED)

    def test_wrong_status(self):
        order = self.order((self.dino, 1))
        services.confirm_order(actor=self.owner, order_id=order.pk)
        with self.assertRaises(DomainError) as ctx:
            services.confirm_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(ctx.exception.code, "wrong_status")
        services.cancel_order(actor=self.owner, order_id=order.pk)
        for status in ("cancelled", "shipped", "delivered", "returned"):
            SalesOrder.objects.filter(pk=order.pk).update(status=status)
            with self.assertRaises(DomainError) as ctx:
                services.cancel_order(actor=self.owner, order_id=order.pk)
            self.assertEqual(ctx.exception.code, "wrong_status", status)

    def test_unit_tracked_item_puts_order_in_production(self):
        litho = make_product("LTH-001", name="Lithophane", tracking_level="unit")
        order = self.order((self.dino, 1), (litho, 1))
        order = services.confirm_order(actor=self.owner, order_id=order.pk)
        self.assertEqual(order.status, SalesOrder.Status.IN_PRODUCTION)
        self.assertFalse(order.items.get(product=litho).reservations.exists())
        self.assert_ledger_ok()


class ListingServiceTests(TestCase):
    def test_concurrent_duplicate_becomes_409_not_500(self):
        from unittest import mock

        from django.db.models import QuerySet

        owner, dino = make_user(), make_product("DSK-001")
        amazon = Channel.objects.get(code="amazon")
        services.create_listing(actor=owner, product=dino, channel=amazon, price=Decimal("199.00"))
        # the pre-check misses the row another request just created; the DB constraint catches it
        with mock.patch.object(QuerySet, "exists", return_value=False):
            with self.assertRaises(DomainError) as ctx:
                services.create_listing(actor=owner, product=dino, channel=amazon, price=Decimal("150.00"))
        self.assertEqual(ctx.exception.code, "duplicate_listing")
        self.assertEqual(ChannelListing.objects.count(), 1)


class SuggestPriceTests(TestCase):
    def setUp(self):
        from apps.core.models import Setting
        from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool

        self.owner, self.dino = make_user(), make_product("DSK-001")
        self.printer, self.spool = make_printer(), make_spool(grams=5000)
        # docs/05 example: 2 h at 100 W and 8/kWh = 1.60, 90 g PLA at 900/kg = 81.00, 9 good -> 9.18
        self.batch, _ = finished_batch_lot(self.owner, self.dino, self.printer, self.spool, qty=9, good=9)
        for key, value in {"wear_per_unit": "1.00", "packing_cost": "10.00", "own_time_per_unit": "0",
                           "shipping_cost_per_unit": "50.00", "profit_pct": "30", "gst_on_fees_pct": "18",
                           "price_ending": "9", "min_profit_per_unit": "0"}.items():  # the floor: #316 tests
            Setting.objects.create(key=key, value=value)
        self.amazon = Channel.objects.get(code="amazon")
        self.amazon.commission_pct = Decimal("10")
        self.amazon.save()

    def test_batch_wear_is_in_the_cost(self):
        from apps.core.tests.factories import finished_batch_lot, make_printer

        printer = make_printer("A1-02", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                               resale_value=Decimal("6000"))
        finished_batch_lot(self.owner, self.dino, printer, self.spool, qty=9, good=9)  # newer batch, 6.00 per hour
        p = services.suggest_price(self.dino, self.amazon)
        self.assertEqual(p["cost_per_good_unit"], Decimal("10.51"))  # (81.00 + 1.60 + 12.00 wear) / 9
        self.assertEqual(p["wear"], Decimal("1.00"))  # the flat extra setting is still added on top

    def test_worked_example(self):
        p = services.suggest_price(self.dino, self.amazon)
        self.assertEqual(p["cost_per_good_unit"], Decimal("9.18"))
        self.assertEqual(p["full_unit_cost"], Decimal("20.18"))  # 9.18 + 1 wear + 10 packing + 0 own time
        self.assertEqual(p["profit"], Decimal("21.05"))  # 30% of 70.18
        # (70.18 + 21.05) / (1 - 0.10 x 1.18) = 103.435... -> 109; fees are charged on 109
        self.assertEqual(p["suggested_price"], Decimal("109.00"))
        self.assertEqual((p["commission"], p["gst_on_commission"]), (Decimal("10.90"), Decimal("1.96")))
        self.assertEqual(p["rounding"], Decimal("4.91"))  # the real extra over profit after fees
        self.assertEqual(p["batch_no"], self.batch.batch_no)

    def test_breakdown_adds_up(self):
        p = services.suggest_price(self.dino, self.amazon)
        parts = ("full_unit_cost", "shipping", "profit", "commission", "gst_on_commission", "rounding")
        self.assertEqual(sum(p[k] for k in parts), p["suggested_price"])
        self.assertEqual(
            p["full_unit_cost"], p["cost_per_good_unit"] + p["wear"] + p["packing"] + p["own_time"]
        )

    def test_latest_batch_is_used(self):
        from apps.core.tests.factories import finished_batch_lot

        newer, _ = finished_batch_lot(self.owner, self.dino, self.printer, self.spool, qty=9, good=3)
        p = services.suggest_price(self.dino, self.amazon)
        self.assertEqual((p["batch_no"], p["cost_per_good_unit"]), (newer.batch_no, Decimal("27.54")))  # 9.18 a piece + 6 x 9.18 waste / 3

    def test_round_to_ending(self):
        cases = [("103.44", 9, "109"), ("109.00", 9, "109"), ("109.01", 9, "119"), ("100.00", 0, "100"),
                 ("100.01", 0, "110"), ("95.20", 5, "105"), ("94.10", 5, "95"), ("95.00", 9, "99")]
        for value, ending, expected in cases:
            self.assertEqual(services.round_to_ending(Decimal(value), ending), Decimal(expected), value)

    def test_no_cost_data(self):
        with self.assertRaises(DomainError) as ctx:
            services.suggest_price(make_product("NEW-001"), self.amazon)
        self.assertEqual(ctx.exception.code, "no_cost_data")

    def test_bad_settings_are_409_not_500(self):
        from apps.core.models import Setting

        for key, value in (("price_ending", "x"), ("price_ending", "9.5"), ("price_ending", "12"),
                           ("profit_pct", "-5"), ("shipping_cost_per_unit", "NaN")):
            Setting.objects.filter(key=key).update(value=value)
            with self.assertRaises(DomainError) as ctx:
                services.suggest_price(self.dino, self.amazon)
            self.assertEqual((ctx.exception.code, ctx.exception.fields["key"]), ("invalid_setting", key), value)
            Setting.objects.filter(key=key).update(value={"price_ending": "9", "profit_pct": "30",
                                                          "shipping_cost_per_unit": "50.00"}[key])

    def test_fees_too_high(self):
        self.amazon.commission_pct = Decimal("90")  # 90% + 18% GST on it > 100%
        with self.assertRaises(DomainError) as ctx:
            services.suggest_price(self.dino, self.amazon)
        self.assertEqual(ctx.exception.code, "fees_too_high")


class LockOrderLotsTests(TestCase):
    """Pins which lots lock_order_lots locks (reuses the ConfirmCancel fixture, not its tests)."""

    setUp = ConfirmCancelTests.setUp
    order = ConfirmCancelTests.order

    def test_locks_exactly_the_active_reservation_lots_in_id_order(self):
        from apps.inventory.models import StockReservation

        order = services.confirm_order(actor=self.owner, order_id=self.order((self.dino, 5), (self.cube, 1)).pk)
        # dino reserved from old_lot (3) and new_lot (2); cube from cube_lot (1)
        expected = sorted([self.old_lot.pk, self.new_lot.pk, self.cube_lot.pk])
        self.assertEqual(services.lock_order_lots(order), expected)
        # a released reservation no longer counts
        StockReservation.objects.filter(lot=self.cube_lot).update(status=StockReservation.Status.RELEASED)
        self.assertEqual(services.lock_order_lots(order), sorted([self.old_lot.pk, self.new_lot.pk]))
