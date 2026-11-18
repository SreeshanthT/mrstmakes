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
