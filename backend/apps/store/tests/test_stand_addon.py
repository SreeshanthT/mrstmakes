"""The desk stand offered with a honeycomb piece (#340): only while listed and in stock, per orientation; ordered
with the piece through the cart as a second line."""
from decimal import Decimal
from unittest import mock

from django.core.cache import cache

from apps.catalog import shop
from apps.catalog.models import Product, ProductImage
from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool, make_user
from apps.honeycomb.models import FrameSize
from apps.honeycomb.tests.test_checkout import CheckoutFixture
from apps.inventory.models import StockLot
from apps.sales.models import OrderItem, SalesOrder

OPTIONS = "/api/v1/store/honeycomb/options/"
CART = "/api/v1/store/cart/"


@mock.patch("apps.store.tasks.send_order_received.delay")
class StandAddonTests(CheckoutFixture):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.owner = make_user()
        self.stand = Product.objects.create(sku="STAND-L-P", name="Desk stand – Large", category="accessory")
        ProductImage.objects.create(product=self.stand, key="catalog/products/s/a.png", ready=True, sort_order=1)
        FrameSize.objects.filter(pk=self.frame.pk).update(stand_portrait=self.stand)

    def frame_stands(self):
        frames = self.client.get(OPTIONS, {"style": "honeycomb"}).data["frames"]
        return next(f for f in frames if f["id"] == self.frame.pk)["stands"]

    def test_offered_only_while_listed_and_in_stock_and_read_live(self, _received):
        self.assertEqual(self.frame_stands(), {"portrait": None, "landscape": None})  # not listed
        shop.set_shop(actor=self.owner, product_id=self.stand.pk, store_price=Decimal("249.00"), shop_published=True)
        self.assertIsNone(self.frame_stands()["portrait"])  # listed, none in stock
        finished_batch_lot(self.owner, self.stand, make_printer(), make_spool(), qty=2, good=2)
        stands = self.frame_stands()  # the options are cached; the stand is read live
        self.assertEqual((stands["portrait"]["sku"], stands["portrait"]["price"], stands["landscape"]),
                         ("STAND-L-P", "249.00", None))
        StockLot.objects.filter(product=self.stand).update(reserved=2)
        self.assertIsNone(self.frame_stands()["portrait"])

    def test_the_piece_and_its_stand_are_ordered_together(self, _received):
        shop.set_shop(actor=self.owner, product_id=self.stand.pk, store_price=Decimal("249.00"), shop_published=True)
        finished_batch_lot(self.owner, self.stand, make_printer(), make_spool(), qty=2, good=2)
        self.client.post(CART, {"quote": str(self.quote.token)}, format="json")
        cart = self.client.post(CART, {"product": "STAND-L-P"}, format="json").data
        self.assertEqual([ln["kind"] for ln in cart["lines"]], ["quote", "product"])
        body = {"name": "Anu Thomas", "phone": "9847012345", "photo_consent": True, "turnstile_token": "test-pass",
                "total": cart["total"],
                "address": {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"}}
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{CART}checkout/", body, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        self.assertEqual(sorted(OrderItem.objects.filter(order=order).values_list("product__sku", flat=True)),
                         sorted(["STAND-L-P", self.frame.product.sku]))
        self.assertEqual(StockLot.objects.get(product=self.stand).reserved, 1)

    def test_a_designs_frame_offers_the_stand_of_the_designs_orientation(self, _received):
        from apps.honeycomb.models import HoneycombDesign, HoneycombDesignPrice
        from apps.honeycomb.services import stand_offers

        shop.set_shop(actor=self.owner, product_id=self.stand.pk, store_price=Decimal("249.00"), shop_published=True)
        finished_batch_lot(self.owner, self.stand, make_printer(), make_spool(), qty=2, good=2)
        offers = stand_offers(FrameSize.objects.filter(pk=self.frame.pk))
        self.assertEqual(list(offers), [(self.frame.pk, "portrait")])
        with mock.patch("apps.honeycomb.services._sellable") as sellable, \
                mock.patch("apps.honeycomb.services._on_sale") as on_sale:
            portrait = HoneycombDesign.objects.create(name="Lotus", status="ready", orient="portrait", art_key="a.png")
            landscape = HoneycombDesign.objects.create(name="Beach", status="ready", orient="landscape", art_key="b.png")
            on_sale.return_value.filter.return_value.order_by.return_value = [portrait, landscape]
            row = HoneycombDesignPrice(design=portrait, frame=self.frame)
            sellable.side_effect = lambda d: [(row, Decimal("2999"))]
            from apps.honeycomb.services import store_designs

            designs = {d["name"]: d for d in store_designs()}
        self.assertEqual(designs["Lotus"]["frames"][0]["stand"]["sku"], "STAND-L-P")
        self.assertIsNone(designs["Beach"]["frames"][0]["stand"])  # no landscape stand linked

    @mock.patch("apps.store.tasks.send_order_confirmation.delay")
    def test_a_piece_and_its_stand_are_packed_together_the_stand_from_stock(self, _confirmation, _received):
        """#341: the cart order is paid, the piece printed, then packing ships both: the stand leaves stock."""
        from django.test import override_settings

        from apps.fulfilment import services as fulfilment
        from apps.honeycomb.models import HoneycombUnit
        from apps.sales import services as sales

        shop.set_shop(actor=self.owner, product_id=self.stand.pk, store_price=Decimal("249.00"), shop_published=True)
        finished_batch_lot(self.owner, self.stand, make_printer(), make_spool(), qty=2, good=2)
        self.client.post(CART, {"quote": str(self.quote.token)}, format="json")
        cart = self.client.post(CART, {"product": "STAND-L-P"}, format="json").data
        body = {"name": "Anu Thomas", "phone": "9847012345", "photo_consent": True, "turnstile_token": "test-pass",
                "total": cart["total"],
                "address": {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"}}
        with self.captureOnCommitCallbacks(execute=True):
            order_no = self.client.post(f"{CART}checkout/", body, format="json").data["order_no"]
        order = SalesOrder.objects.get(order_no=order_no)
        with self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=self.owner, order_id=order.pk, method="cash")
        order.refresh_from_db()
        self.assertEqual(order.status, "in_production")  # the piece is still to print; the stand is held
        HoneycombUnit.objects.filter(order_item__order=order).update(status="done")
        sales.refresh_order_status(order, self.owner)
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")
        with override_settings(SHIPPING_CARRIER="fake", SHIPPING_ALLOW_FAKE=True, SHIPPING_FAKE_FAIL=False):
            fulfilment.ship_order(actor=self.owner, order_id=order.pk, weight_g=900, dimensions_cm=[40, 35, 8])
        lot = StockLot.objects.get(product=self.stand)
        self.assertEqual((lot.on_hand, lot.reserved), (1, 0))
        # the panel's order page lists both lines by name and kind
        self.client.force_authenticate(self.owner)
        items = self.client.get(f"/api/v1/orders/{order.pk}/").data["items"]
        self.assertEqual(sorted((i["name"], i["from_stock"]) for i in items),
                         sorted([("Desk stand – Large", True), (self.frame.product.name, False)]))
