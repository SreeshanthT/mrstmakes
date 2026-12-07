"""Ready-made honeycomb designs printed ahead and kept in stock (#361): a stock product per (design, frame), sold from
stock at the design's price while there is some; out of stock the design is still ordered and printed, and the store
says how long that takes."""
from decimal import Decimal
from unittest import mock

from apps.catalog.models import Product
from apps.core.models import Setting
from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool, make_user
from apps.honeycomb.models import HoneycombDesignPrice, HoneycombUnit
from apps.honeycomb.tests.test_designs import DESIGNS, STORE, DesignFixture
from apps.inventory.models import StockLot
from apps.sales.models import OrderItem, SalesOrder
from apps.store.tests.helpers import sign_in

CART = f"{STORE}cart/"
ADDRESS = {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"}


class DesignStockTests(DesignFixture):
    def make_stock(self, design, frame):
        res = self.client.post(f"{DESIGNS}{design.pk}/stock/", {"frame": frame.pk}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        return HoneycombDesignPrice.objects.get(design=design, frame=frame).stock_product

    def stock_up(self, product, qty=2):
        finished_batch_lot(self.owner, product, make_printer(f"A1-{product.pk}"), make_spool(), qty=qty, good=qty)

    def store_frames(self):
        self.client.force_authenticate(None)
        data = self.client.get(f"{STORE}designs/?kind=honeycomb").data
        self.client.force_authenticate(self.owner)
        return data[0], {f["frame"]["id"]: f for f in data[0]["frames"]}

    def test_a_stock_product_is_made_once_per_frame_from_the_priced_piece(self):
        design = self.on_sale()
        product = self.make_stock(design, self.small)
        source = HoneycombDesignPrice.objects.get(design=design, frame=self.small).quote
        self.assertEqual((product.sku, product.category, product.tracking_level),
                         (f"HCD-{design.pk}-{self.small.pk}", "honeycomb", "batch"))
        self.assertEqual((product.weight_g, product.print_minutes), (source.final_grams, source.final_minutes))
        self.assertIn("Small", product.name)
        again = self.make_stock(design, self.small)  # made once
        self.assertEqual(again.pk, product.pk)
        prices = self.client.get(f"{DESIGNS}{design.pk}/prices/").data
        small = next(p for p in prices if p["frame"]["id"] == self.small.pk)
        self.assertEqual(small["stock"], {"product": product.pk, "sku": product.sku, "available": 0})
        self.assertFalse(Product.objects.filter(shop_published=True, pk=product.pk).exists())  # never on /shop

    def test_not_priced_is_refused(self):
        design = self.make()
        HoneycombDesignPrice.objects.create(design=design, frame=self.small)
        res = self.client.post(f"{DESIGNS}{design.pk}/stock/", {"frame": self.small.pk}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["frame"]))

    def test_the_store_shows_stock_only_while_there_is_some_and_the_print_days(self):
        design = self.on_sale()
        product = self.make_stock(design, self.small)
        lotus, frames = self.store_frames()
        self.assertEqual(lotus["print_days"], 7)
        self.assertIsNone(frames[self.small.pk]["stock"])  # made, nothing printed yet
        self.stock_up(product)
        Setting.objects.update_or_create(key="design_print_days", defaults={"value": "10"})
        lotus, frames = self.store_frames()
        self.assertEqual((frames[self.small.pk]["stock"], frames[self.large.pk]["stock"], lotus["print_days"]),
                         ({"sku": product.sku, "available": 2}, None, 10))
        StockLot.objects.filter(product=product).update(reserved=2)
        self.assertIsNone(self.store_frames()[1][self.small.pk]["stock"])

    @mock.patch("apps.store.tasks.send_order_received.delay")
    def test_in_stock_is_ordered_from_stock_at_the_designs_price(self, _received):
        design = self.on_sale()
        product = self.make_stock(design, self.small)
        self.stock_up(product)
        HoneycombDesignPrice.objects.filter(design=design, frame=self.small).update(price_override=Decimal("1999"))
        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": "offline"})
        self.client.force_authenticate(None)
        sign_in(self.client)
        cart = self.client.post(CART, {"product": product.sku}, format="json").data
        line = cart["lines"][0]
        self.assertEqual((line["kind"], line["unit_price"], line["problem"]), ("product", "1999.00", None))
        self.assertTrue(line["image_url"])  # the design's art
        # the Owner's price changes: the cart follows the design, so in stock or not the customer pays the same
        HoneycombDesignPrice.objects.filter(design=design, frame=self.small).update(price_override=Decimal("2099"))
        cart = self.client.get(CART).data
        self.assertEqual((cart["lines"][0]["unit_price"], cart["lines"][0]["price_changed"]), ("2099.00", "1999.00"))
        body = {"name": "Anu Thomas", "phone": "9847012345", "photo_consent": True, "turnstile_token": "test-pass",
                "total": cart["total"],
                "address": ADDRESS}
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{CART}checkout/", body, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        item = OrderItem.objects.get(order=order)
        self.assertEqual((item.product, item.honeycomb_quote), (product, None))
        self.assertEqual(StockLot.objects.get(product=product).reserved, 1)
        from apps.sales import services as sales

        with mock.patch("apps.store.tasks.send_order_confirmation.delay"), self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=self.owner, order_id=order.pk, method="cash")
        order.refresh_from_db()
        self.assertEqual(order.status, "ready")  # nothing to print: straight to packing
        self.assertFalse(HoneycombUnit.objects.filter(order_item__order=order).exists())

    @mock.patch("apps.store.tasks.send_order_received.delay")
    def test_off_sale_the_stock_line_is_refused(self, _received):
        design = self.on_sale()
        product = self.make_stock(design, self.small)
        self.stock_up(product)
        self.client.force_authenticate(None)
        sign_in(self.client)
        cart = self.client.post(CART, {"product": product.sku}, format="json").data
        design.published = False
        design.save(update_fields=["published"])
        cart = self.client.get(CART).data
        self.assertEqual(cart["lines"][0]["problem"], "No longer on sale.")
        body = {"name": "Anu Thomas", "phone": "9847012345", "photo_consent": True, "turnstile_token": "test-pass",
                "total": cart["total"],
                "address": ADDRESS}
        res = self.client.post(f"{CART}checkout/", body, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "not_on_sale"))
        self.assertEqual(self.client.post(CART, {"product": "NOPE"}, format="json").status_code, 404)

    @mock.patch("apps.store.tasks.send_order_received.delay")
    def test_an_all_black_design_in_stock_goes_with_its_stand(self, _received):
        from apps.catalog import shop
        from apps.catalog.models import ProductImage
        from apps.honeycomb.models import FrameSize

        design = self.on_sale()
        product = self.make_stock(design, self.small)
        self.stock_up(product)
        stand = Product.objects.create(sku="STAND-S-P", name="Desk stand – Small", category="accessory")
        ProductImage.objects.create(product=stand, key="catalog/products/s/a.png", ready=True, sort_order=1)
        FrameSize.objects.filter(pk=self.small.pk).update(stand_portrait=stand)
        shop.set_shop(actor=self.owner, product_id=stand.pk, store_price=Decimal("249.00"), shop_published=True)
        self.stock_up(stand)
        prices = self.client.get(f"{DESIGNS}{design.pk}/prices/").data
        small = next(p for p in prices if p["frame"]["id"] == self.small.pk)
        self.assertEqual((small["stock"]["available"], small["stand"]["sku"]), (2, "STAND-S-P"))
        _, frames = self.store_frames()
        self.assertEqual((frames[self.small.pk]["stock"]["sku"], frames[self.small.pk]["stand"]["sku"]),
                         (product.sku, "STAND-S-P"))
        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": "offline"})
        self.client.force_authenticate(None)
        sign_in(self.client)
        self.client.post(CART, {"product": product.sku}, format="json")
        cart = self.client.post(CART, {"product": "STAND-S-P"}, format="json").data
        body = {"name": "Anu Thomas", "phone": "9847012345", "photo_consent": True, "turnstile_token": "test-pass",
                "total": cart["total"],
                "address": ADDRESS}
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{CART}checkout/", body, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(sorted(OrderItem.objects.filter(order__order_no=res.data["order_no"])
                                .values_list("product__sku", flat=True)), sorted([product.sku, "STAND-S-P"]))
        self.assertEqual((StockLot.objects.get(product=product).reserved, StockLot.objects.get(product=stand).reserved),
                         (1, 1))

    def test_new_settings_unlink_the_stock_and_keep_it(self):
        design = self.on_sale()
        product = self.make_stock(design, self.small)
        self.stock_up(product)
        with mock.patch("apps.honeycomb.services.price_design"):
            res = self.client.patch(f"{DESIGNS}{design.pk}/", {"orient": "landscape"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertFalse(HoneycombDesignPrice.objects.filter(stock_product__isnull=False).exists())
        self.assertEqual(StockLot.objects.get(product=product).on_hand, 2)  # the pieces stay in stock

    def test_new_art_unlinks_the_stock(self):
        design = self.on_sale()
        self.make_stock(design, self.small)
        self.upload_art(design)
        self.assertFalse(HoneycombDesignPrice.objects.filter(stock_product__isnull=False).exists())

    def test_roles(self):
        design = self.on_sale()
        for role, code in (("Production", 201), ("Packing", 403), ("Support", 403)):
            self.client.force_authenticate(make_user(role.lower(), role))
            res = self.client.post(f"{DESIGNS}{design.pk}/stock/", {"frame": self.large.pk}, format="json")
            self.assertEqual(res.status_code, code, role)
