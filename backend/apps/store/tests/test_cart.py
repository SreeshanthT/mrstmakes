"""The cart, its checkout and the wishlist (#339): a stocked product, a lithophane quote and a honeycomb quote in one
order; stock reserved at checkout; prices and stock checked again."""
from decimal import Decimal
from unittest import mock

from rest_framework.test import APIClient

from apps.catalog import shop
from apps.catalog.models import Product, ProductImage
from apps.core.tests.factories import finished_batch_lot, make_printer, make_spool, make_user
from apps.honeycomb.tests.test_checkout import CheckoutFixture
from apps.inventory.models import StockLot, StockReservation
from apps.sales import services as sales
from apps.sales.models import OrderItem, SalesOrder
from apps.store.models import StoreCartLine, StoreWishlistItem
from apps.store.tests.helpers import sign_in
from apps.store.tests.test_orders import make_quote, make_size

CART = "/api/v1/store/cart/"
SHIP = {"name": "Anu Thomas", "phone": "9847012345", "photo_consent": True, "turnstile_token": "test-pass",
        "address": {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"}}


@mock.patch("apps.store.tasks.send_order_received.delay")
class CartTests(CheckoutFixture):
    def setUp(self):
        super().setUp()
        owner = make_user()
        self.dino = Product.objects.create(sku="DSK-001", name="Desk dino", category="decor")
        ProductImage.objects.create(product=self.dino, key="catalog/products/x/a.png", ready=True, sort_order=1)
        shop.set_shop(actor=owner, product_id=self.dino.pk, store_price=Decimal("499.00"), shop_published=True)
        finished_batch_lot(owner, self.dino, make_printer(), make_spool(), qty=3, good=3)
        self.litho = make_quote(make_size())

    def add(self, **body):
        return self.client.post(CART, body, format="json")

    def checkout(self, client=None, **over):
        client = client or self.client
        body = {**SHIP, "total": client.get(CART).data["total"], **over}  # the total the customer saw
        with self.captureOnCommitCallbacks(execute=True):
            return client.post(f"{CART}checkout/", body, format="json")

    def test_a_mixed_cart_becomes_one_order_with_its_stock_reserved(self, _received):
        self.assertEqual(self.add(product="DSK-001", qty=2).status_code, 201)
        self.add(quote=str(self.litho.token))
        res = self.add(quote=str(self.quote.token))
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(Decimal(res.data["total"]), sum(Decimal(ln["line_total"]) for ln in res.data["lines"]))
        self.assertTrue(res.data["can_checkout"])
        res = self.checkout()
        self.assertEqual(res.status_code, 201, res.data)
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        self.assertEqual(order.customer.store_account, self.account)
        self.assertEqual(sorted(OrderItem.objects.filter(order=order).values_list("product__sku", "qty")),
                         sorted([("DSK-001", 2), (self.litho.size.product.sku, 1), (self.quote.frame.product.sku, 1)]))
        self.assertEqual(order.total, Decimal(res.data["total"]))
        # two units held at checkout; one left in the shop
        self.assertEqual(StockLot.objects.get(product=self.dino).reserved, 2)
        self.assertEqual(self.client.get("/api/v1/store/shop/DSK-001/").data["few_left"], True)
        self.litho.refresh_from_db()
        self.quote.refresh_from_db()
        self.assertEqual((self.litho.status, self.quote.status), ("ordered", "ordered"))
        self.assertEqual(self.client.get(CART).data["lines"], [])
        # paid: confirming reserves nothing twice
        with self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=make_user("o2"), order_id=order.pk, method="cash")
        self.assertEqual(StockLot.objects.get(product=self.dino).reserved, 2)
        self.assertEqual(StockReservation.objects.filter(order_item__order=order, status="active").count(), 1)

    def test_stock_is_checked_on_every_read_and_at_checkout(self, _received):
        self.add(product="DSK-001", qty=3)
        other = APIClient()
        sign_in(other, "someone@example.com")
        other.post(CART, {"product": "DSK-001", "qty": 2}, format="json")
        self.assertEqual(self.checkout(other).status_code, 201)
        cart = self.client.get(CART).data
        self.assertEqual((cart["lines"][0]["problem"], cart["can_checkout"]), ("Only 1 left.", False))
        res = self.checkout()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "out_of_stock"))
        self.assertEqual(res.data["error"]["fields"]["line"], cart["lines"][0]["id"])
        self.assertEqual(SalesOrder.objects.count(), 1)  # nothing of the refused order stays
        self.assertEqual(StockLot.objects.get(product=self.dino).reserved, 2)
        line = cart["lines"][0]["id"]
        self.client.patch(f"{CART}{line}/", {"qty": 1}, format="json")
        self.assertEqual(self.checkout().status_code, 201)

    def test_the_order_is_refused_at_a_total_the_customer_did_not_see(self, _received):
        self.add(product="DSK-001")
        Product.objects.filter(pk=self.dino.pk).update(store_price=Decimal("549.00"))
        res = self.checkout(total="499.00")  # the page still showed the old total
        self.assertEqual((res.status_code, res.data["error"]["code"], res.data["error"]["fields"]["total"]),
                         (409, "price_changed", "549.00"))
        # reading changes nothing: the change stays flagged until it is ordered
        for _ in range(2):
            self.assertEqual(self.client.get(CART).data["lines"][0]["price_changed"], "499.00")
        res = self.checkout()  # at the total now shown
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(SalesOrder.objects.get(order_no=res.data["order_no"]).total, Decimal("549.00"))

    def test_with_gst_the_cart_total_is_exactly_what_the_order_charges(self, _received):
        from apps.core.models import Setting

        Setting.objects.update_or_create(key="store_gst_pct", defaults={"value": "18"})
        Product.objects.filter(pk=self.dino.pk).update(store_price=Decimal("599.00"))
        self.add(product="DSK-001", qty=3)
        self.add(quote=str(self.litho.token))
        cart = self.client.get(CART).data
        res = self.checkout()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(SalesOrder.objects.get(order_no=res.data["order_no"]).total, Decimal(cart["total"]))
        self.assertEqual(res.data["amount"], int(Decimal(cart["total"]) * 100))

    def test_one_unpaid_cart_order_at_a_time_and_it_can_be_paid_again(self, _received):
        from apps.core.models import Setting

        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": "razorpay"})
        self.add(product="DSK-001")
        first = self.checkout().data
        self.add(product="DSK-001")
        res = self.checkout()
        self.assertEqual((res.status_code, res.data["error"]["code"], res.data["error"]["fields"]["public_token"]),
                         (409, "unpaid_order", first["public_token"]))
        again = self.client.post(f"/api/v1/store/account/orders/{first['public_token']}/pay/", {}, format="json")
        self.assertEqual((again.status_code, again.data["razorpay_order_id"]), (200, first["razorpay_order_id"]))
        other = APIClient()
        sign_in(other, "someone@example.com")
        self.assertEqual(other.post(f"/api/v1/store/account/orders/{first['public_token']}/pay/", {},
                                    format="json").status_code, 404)

    def test_a_gateway_failure_keeps_the_order_to_pay_later(self, _received):
        from apps.core.exceptions import DomainError
        from apps.core.models import Setting

        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": "razorpay"})
        self.add(product="DSK-001")
        with mock.patch("apps.store.services._open_payment",
                        side_effect=DomainError("payment_unavailable", "The gateway is down.", {}, status_code=502)):
            res = self.checkout()
        self.assertEqual(res.status_code, 502)
        token = res.data["error"]["fields"]["public_token"]
        self.assertIn("pay it from your account", res.data["error"]["message"])
        res = self.client.post(f"/api/v1/store/account/orders/{token}/pay/", {}, format="json")
        self.assertEqual(res.status_code, 200, res.data)

    def test_confirming_reserves_only_what_an_item_does_not_hold(self, _received):
        self.add(product="DSK-001", qty=2)
        order = SalesOrder.objects.get(order_no=self.checkout().data["order_no"])
        item = order.items.get(product=self.dino)
        StockReservation.objects.filter(order_item=item).update(qty=1)  # as if one unit were held
        StockLot.objects.filter(product=self.dino).update(reserved=1)
        sales.confirm_order(actor=None, order_id=order.pk)
        self.assertEqual(sum(StockReservation.objects.filter(order_item=item, status="active")
                             .values_list("qty", flat=True)), 2)
        self.assertEqual(StockLot.objects.get(product=self.dino).reserved, 2)

    def test_the_nightly_cancel_gives_the_stock_and_quotes_back(self, _received):
        import datetime

        from django.utils import timezone

        from apps.store import services as store

        self.add(product="DSK-001", qty=2)
        self.add(quote=str(self.litho.token))
        order = SalesOrder.objects.get(order_no=self.checkout().data["order_no"])
        store.cancel_unpaid_store_orders(now=timezone.now() + datetime.timedelta(days=60))
        order.refresh_from_db()
        self.litho.refresh_from_db()
        self.assertEqual((order.status, StockLot.objects.get(product=self.dino).reserved, self.litho.status),
                         ("cancelled", 0, "expired"))

    def test_cancelling_an_unpaid_cart_order_gives_the_stock_back(self, _received):
        self.add(product="DSK-001", qty=2)
        order = SalesOrder.objects.get(order_no=self.checkout().data["order_no"])
        sales.cancel_order(actor=None, order_id=order.pk)
        self.assertEqual(StockLot.objects.get(product=self.dino).reserved, 0)

    def test_the_browsers_cart_is_merged_at_sign_in_and_bad_lines_are_skipped(self, _received):
        self.add(product="DSK-001")
        res = self.client.post(f"{CART}merge/", {"lines": [
            {"product": "DSK-001", "qty": 1}, {"quote": str(self.litho.token)}, {"product": "NOPE"},
            {"quote": "6c7d3e2a-1f4b-4e0a-9d6f-8a1b2c3d4e5f"}, {}]}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual([(ln["kind"], ln["qty"]) for ln in res.data["lines"]], [("product", 2), ("quote", 1)])

    def test_lines_and_refusals(self, _received):
        self.assertEqual(self.add(product="NOPE").status_code, 404)
        self.quote.status = "ordered"
        self.quote.save()
        res = self.add(quote=str(self.quote.token))
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "quote_not_orderable"))
        res = self.add(quote=str(self.litho.token))
        line = res.data["lines"][0]["id"]
        self.assertEqual(self.client.patch(f"{CART}{line}/", {"qty": 2}, format="json").status_code, 400)
        res = self.checkout(photo_consent=False)
        self.assertEqual(res.status_code, 400)
        # another account's line is not found; the empty cart cannot be ordered
        other = APIClient()
        sign_in(other, "someone@example.com")
        self.assertEqual(other.delete(f"{CART}{line}/").status_code, 404)
        self.assertEqual(other.post(f"{CART}checkout/", {**SHIP, "total": "0"}, format="json").data["error"]["code"],
                         "cart_empty")
        self.client.cookies.clear()
        self.assertEqual(self.client.get(CART).status_code, 401)

    def test_the_wishlist(self, _received):
        res = self.client.post("/api/v1/store/account/wishlist/", {"product": "DSK-001"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.client.post("/api/v1/store/account/wishlist/", {"product": "DSK-001"}, format="json")  # once only
        rows = self.client.get("/api/v1/store/account/wishlist/").data
        self.assertEqual([(r["name"], r["link"], r["on_sale"], r["price"]) for r in rows],
                         [("Desk dino", "/shop/DSK-001", True, "499.00")])
        Product.objects.filter(pk=self.dino.pk).update(active=False)
        self.assertFalse(self.client.get("/api/v1/store/account/wishlist/").data[0]["on_sale"])
        self.assertEqual(self.client.post("/api/v1/store/account/wishlist/", {"product": "NOPE"},
                                          format="json").status_code, 404)
        self.client.delete(f"/api/v1/store/account/wishlist/{rows[0]['id']}/")
        self.assertFalse(StoreWishlistItem.objects.exists())
        self.assertFalse(StoreCartLine.objects.exists())
