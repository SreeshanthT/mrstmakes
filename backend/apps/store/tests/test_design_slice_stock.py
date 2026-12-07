"""Ready-made lithophane designs printed ahead and kept in stock (#362): a stock product per (design, size), sold
from stock at the design's price while there is some; out of stock it is ordered and printed as before."""
from decimal import Decimal
from unittest import mock

from apps.catalog import shop
from apps.catalog.models import DesignSlice, Product
from apps.core.models import Setting
from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool, make_user
from apps.inventory.models import StockLot
from apps.sales.models import OrderItem, SalesOrder

from .helpers import sign_in
from .test_designs import DESIGNS, DesignFixture

CART = "/api/v1/store/cart/"
ADDRESS = {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"}


class SliceStockTests(DesignFixture):
    def setUp(self):
        super().setUp()
        self.owner = make_user("owner-362")

    def make_stock(self, slice_row=None, user=None):
        self.client.force_authenticate(user or self.owner)
        row = slice_row or self.slice
        res = self.client.post(f"/api/v1/products/{row.product_id}/design-slices/stock/", {"slice": row.pk},
                               format="json")
        self.client.force_authenticate(None)
        self.assertIn(res.status_code, (200, 201), res.data)
        row.refresh_from_db()
        return row.stock_product

    def stock_up(self, product, qty=2):
        finished_batch_lot(self.owner, product, make_printer(f"A1-{product.pk}"), make_spool(), qty=qty, good=qty)

    def store_size(self):
        data = self.client.get(DESIGNS).data
        return data[0], data[0]["sizes"][0]

    def test_a_stock_product_is_made_once_per_size(self):
        product = self.make_stock()
        self.assertEqual((product.sku, product.category, product.tracking_level, product.is_design),
                         (f"LITHO-STAR-{self.size.pk}", "lithophane", "batch", False))
        self.assertEqual((product.weight_g, product.print_minutes), (Decimal("42.00"), 160))
        self.assertEqual(self.make_stock().pk, product.pk)
        self.client.force_authenticate(self.owner)
        rows = self.client.get(f"/api/v1/products/{self.design.pk}/design-slices/").data
        self.assertEqual(rows[0]["stock"], {"product": product.pk, "sku": product.sku, "available": 0})
        self.assertIn("design's page", shop.listable_problem(product))  # never on /shop

    def test_a_slice_not_ready_is_refused_and_the_action_needs_add_product(self):
        DesignSlice.objects.filter(pk=self.slice.pk).update(status="failed")
        self.client.force_authenticate(self.owner)
        url = f"/api/v1/products/{self.design.pk}/design-slices/stock/"
        res = self.client.post(url, {"slice": self.slice.pk}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["slice"]))
        self.client.force_authenticate(make_user("support-362", "Support"))
        self.assertEqual(self.client.post(url, {"slice": self.slice.pk}, format="json").status_code, 403)

    def test_the_store_shows_stock_only_while_there_is_some(self):
        product = self.make_stock()
        design, size = self.store_size()
        self.assertEqual((size["stock"], design["print_days"]), (None, 7))
        self.stock_up(product)
        self.assertEqual(self.store_size()[1]["stock"], {"sku": product.sku, "available": 2})

    @mock.patch("apps.store.tasks.send_order_received.delay")
    def test_in_stock_is_ordered_from_stock_at_the_designs_price(self, _received):
        product = self.make_stock()
        self.stock_up(product)
        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": "offline"})
        sign_in(self.client)
        cart = self.client.post(CART, {"product": product.sku}, format="json").data
        line = cart["lines"][0]
        self.assertEqual((line["unit_price"], line["problem"], line["link"]),
                         ("499.00", None, f"/designs/lithophane?d={self.design.pk}"))
        body = {"name": "Anu Thomas", "phone": "9847012345", "photo_consent": True, "turnstile_token": "test-pass",
                "total": cart["total"], "address": ADDRESS}
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{CART}checkout/", body, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        item = OrderItem.objects.get(order=SalesOrder.objects.get(order_no=res.data["order_no"]))
        self.assertEqual((item.product, item.store_quote), (product, None))
        self.assertEqual(StockLot.objects.get(product=product).reserved, 1)

    @mock.patch("apps.store.tasks.send_order_received.delay")
    def test_off_sale_or_new_artwork_and_a_new_size_shape_stop_it(self, _received):
        product = self.make_stock()
        self.stock_up(product)
        sign_in(self.client)
        self.client.post(CART, {"product": product.sku}, format="json")
        Product.objects.filter(pk=self.design.pk).update(store_published=False)
        self.assertEqual(self.client.get(CART).data["lines"][0]["problem"], "No longer on sale.")
        Product.objects.filter(pk=self.design.pk).update(store_published=True)
        # a size of another shape: the pieces printed before do not fit it
        from apps.catalog import services as catalog

        catalog.update_size(actor=self.owner, size_id=self.size.pk, width_mm=self.size.width_mm + 10)
        self.slice.refresh_from_db()
        self.assertIsNone(self.slice.stock_product)
        self.assertEqual(StockLot.objects.get(product=product).on_hand, 2)  # the pieces stay in stock

    def test_new_artwork_unlinks_the_stock(self):
        from apps.catalog import services as catalog
        from apps.core import storage

        self.make_stock()
        Product.objects.filter(pk=self.design.pk).update(design_image_pending_key="catalog/designs/new.png")
        storage.put_bytes("catalog/designs/new.png", b"new art", "image/png")
        with self.captureOnCommitCallbacks(execute=False):
            catalog.confirm_design_image(actor=self.owner, product_id=self.design.pk)
        self.slice.refresh_from_db()
        self.assertIsNone(self.slice.stock_product)
