"""Website checkout (docs/06 "POST /store/orders/"; #175). The payment gateway is the fake one."""
import datetime
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.catalog import services as catalog
from apps.catalog.models import Product
from apps.core.models import Setting
from apps.sales.models import Channel, Customer, OrderItem, SalesOrder
from apps.store import services
from apps.store.models import LithophaneQuote
from apps.store.tests.helpers import sign_in

URL = "/api/v1/store/orders/"
S = LithophaneQuote.Status


def make_size():
    product = Product.objects.create(sku="LITHO-A5", name="Lithophane", category="lithophane", tracking_level="unit")
    return catalog.create_size(actor=None, name="10 x 15 cm", width_mm=Decimal("100"), height_mm=Decimal("150"),
                               product=product)


def make_quote(size, **over):
    now = timezone.now()
    fields = dict(size=size, status=S.READY, final_price=Decimal("349.00"), final_grams=Decimal("40"),
                  final_minutes=150, est_price=Decimal("339.00"), price_accepted_at=now, consent_at=now,
                  expires_at=now + datetime.timedelta(days=7), photo_key="store/quotes/x/checked/photo.jpg")
    fields.update(over)
    return LithophaneQuote.objects.create(**fields)


@override_settings(TURNSTILE_ALLOW_FAKE=True, TURNSTILE_SECRET="", PAYMENT_GATEWAY="fake", PAYMENT_ALLOW_FAKE=True,
                   PAYMENT_FAKE_FAIL=False)
class OrderFixture(APITestCase):
    """Online checkout (store_payment_mode razorpay, fake gateway); offline orders: test_offline_checkout."""

    payment_mode = "razorpay"

    def setUp(self):
        cache.clear()
        Setting.objects.update_or_create(key="store_gst_pct", defaults={"value": "18"})
        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": self.payment_mode})
        self.size = make_size()
        self.quote = make_quote(self.size)
        self.account = sign_in(self.client)  # ordering needs a signed-in account (#337)

    def body(self, **over):
        return {"quote": str(self.quote.token), "name": "Anu  Thomas", "phone": "+91 98470 12345",
                "email": "Anu@Example.com", "photo_consent": True, "turnstile_token": "test-pass",
                "address": {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"},
                **over}

    def order(self, **over):
        return self.client.post(URL, self.body(**over), format="json")


class PlaceOrderTests(OrderFixture):
    def test_happy_path(self):
        res = self.order()
        self.assertEqual(res.status_code, 201, res.data)
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        self.assertEqual((order.channel.code, order.channel_order_ref, order.status, order.payment_status),
                         ("website", f"Q{self.quote.pk}", "new", "pending"))  # never the token
        # the quote's price already holds the GST: the order records it, and the total is the quoted price
        self.assertEqual((order.subtotal, order.gst_amount, order.total, order.shipping_fee),
                         (Decimal("295.76"), Decimal("53.24"), Decimal("349.00"), Decimal("0.00")))
        item = OrderItem.objects.get(order=order)
        self.assertEqual((item.product, item.qty, item.gst_rate, item.store_quote),
                         (self.size.product, 1, Decimal("18.00"), self.quote))
        customer = order.customer
        self.assertEqual((customer.name, customer.phone, customer.email, customer.source_channel.code),
                         ("Anu Thomas", "9847012345", "anu@example.com", "website"))
        self.assertEqual(customer.address_json,
                         {"line1": "12 MG Road", "city": "Kochi", "state": "Kerala", "pincode": "682011"})
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, S.ORDERED)
        self.assertTrue(order.payment_ref.startswith("order_FAKE"))
        self.assertEqual(res.data["razorpay_order_id"], order.payment_ref)
        self.assertEqual((res.data["amount"], res.data["currency"], res.data["key_id"]), (34900, "INR", ""))
        self.assertEqual(res.data["public_token"], str(order.public_token))
        self.assertEqual(res.data["prefill"], {"name": "Anu Thomas", "email": "anu@example.com",
                                               "contact": "9847012345"})

    @override_settings(PAYMENT_GATEWAY="razorpay", RAZORPAY_KEY_ID="rzp_test_abc", RAZORPAY_KEY_SECRET="s",
                       RAZORPAY_WEBHOOK_SECRET="w")
    def test_the_razorpay_key_id_is_handed_to_the_checkout(self):
        from apps.sales.payments import GatewayOrder
        with mock.patch("apps.sales.payments.razorpay.RazorpayGateway.create_order",
                        return_value=GatewayOrder(id="order_RZP1", amount_paise=34900)) as create:
            res = self.order()
        self.assertEqual((res.status_code, res.data["key_id"], res.data["razorpay_order_id"]),
                         (201, "rzp_test_abc", "order_RZP1"))
        amount, receipt, notes = create.call_args.args
        self.assertEqual((amount, receipt, notes["quote"]), (34900, res.data["order_no"], f"Q{self.quote.pk}"))

    def test_placing_it_again_returns_the_same_order(self):
        first = self.order()
        again = self.order(phone="09847012345", email="anu@example.com")  # the same details, written differently
        self.assertEqual((first.status_code, again.status_code), (201, 200))
        self.assertEqual(again.data["order_no"], first.data["order_no"])
        self.assertEqual(again.data["razorpay_order_id"], first.data["razorpay_order_id"])
        self.assertEqual(SalesOrder.objects.count(), 1)

    def test_other_details_on_an_ordered_quote_are_refused(self):
        self.order()
        for over in ({"name": "Someone Else"},
                     {"address": {"line1": "New street 4", "city": "Kochi", "state": "Kerala", "pin": "682011"}}):
            with self.subTest(over):
                res = self.order(**over)
                self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "order_exists"))
                self.assertNotIn("Anu", str(res.data))  # a quote token alone never shows whose order it is
        self.assertEqual(Customer.objects.get().address_json["line1"], "12 MG Road")

    def test_a_paid_order_is_not_offered_for_payment_again(self):
        first = self.order()
        SalesOrder.objects.filter(order_no=first.data["order_no"]).update(payment_status="paid")
        res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "already_paid"))
        self.assertEqual(res.data["error"]["fields"]["public_token"], first.data["public_token"])

    def test_a_quote_whose_order_is_gone_is_refused(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(status=S.ORDERED)
        res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "order_cancelled"))

    def test_a_price_below_one_rupee_is_refused(self):
        self.quote = make_quote(self.size, final_price=Decimal("0.50"))
        res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "store_not_configured"))
        self.assertFalse(SalesOrder.objects.exists())

    def test_an_inactive_product_is_refused(self):
        Product.objects.filter(pk=self.size.product_id).update(active=False)
        res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "product_inactive"))

    def test_a_cancelled_order_is_not_handed_out_again(self):
        first = self.order()
        SalesOrder.objects.filter(order_no=first.data["order_no"]).update(status="cancelled")
        res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "order_cancelled"))

    def test_quote_refusals(self):
        cases = {
            "quote_not_ready": dict(status=S.SLICING, final_price=None, final_grams=None, final_minutes=None),
            "price_not_accepted": dict(price_accepted_at=None),
            "quote_expired": dict(expires_at=timezone.now() - datetime.timedelta(minutes=1)),
        }
        for code, over in cases.items():
            with self.subTest(code):
                self.quote = make_quote(self.size, **over)
                res = self.order()
                self.assertEqual((res.status_code, res.data["error"]["code"]), (409, code))
        self.assertFalse(SalesOrder.objects.exists())

    def test_unknown_and_test_quotes_are_404(self):
        import uuid
        self.assertEqual(self.order(quote=str(uuid.uuid4())).status_code, 404)
        self.quote = make_quote(self.size, is_test=True)
        self.assertEqual(self.order().status_code, 404)

    def test_input_is_checked(self):
        cases = {
            "photo_consent": dict(photo_consent=False),
            "phone": dict(phone="12345"),
            "address": dict(address={"line1": "x", "city": "Kochi", "state": "Kerala", "pin": "68201"}),
            "name": dict(name="   "),
        }
        for field, over in cases.items():
            with self.subTest(field):
                res = self.order(**over)
                self.assertEqual(res.status_code, 400, res.data)
                self.assertIn(field, res.data["error"]["fields"])
        self.assertFalse(SalesOrder.objects.exists())

    def test_phone_forms(self):
        from apps.store.serializers import StoreOrderCreateSerializer
        for raw in ("9847012345", "+919847012345", "09847012345", "98470-12345", "+91 98470 12345"):
            with self.subTest(raw):
                self.assertEqual(StoreOrderCreateSerializer().validate_phone(raw), "9847012345")

    @override_settings(TURNSTILE_ALLOW_FAKE=False)
    def test_turnstile_is_required(self):
        res = self.order()
        self.assertEqual(res.status_code, 400)
        self.assertFalse(SalesOrder.objects.exists())

    def test_a_gateway_failure_is_502_and_trying_again_opens_the_payment(self):
        with override_settings(PAYMENT_FAKE_FAIL=True):
            res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (502, "payment_unavailable"))
        order = SalesOrder.objects.get()  # kept, so the order number sequence never waits on the gateway
        self.assertEqual((order.payment_ref, order.status), ("", "new"))
        again = self.order()
        self.assertEqual((again.status_code, again.data["order_no"]), (200, order.order_no))
        order.refresh_from_db()
        self.assertTrue(order.payment_ref.startswith("order_FAKE"))
        self.assertEqual(again.data["razorpay_order_id"], order.payment_ref)

    def test_inactive_website_channel(self):
        Channel.objects.filter(code="website").update(active=False)
        res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "store_not_configured"))


class CustomerTests(OrderFixture):
    def test_the_same_details_reuse_the_customer(self):
        self.order()
        self.quote = make_quote(self.size)
        self.order()
        self.assertEqual(Customer.objects.count(), 1)
        self.assertEqual(SalesOrder.objects.values("customer").distinct().count(), 1)

    def test_other_details_never_change_an_existing_customer(self):
        self.order()
        self.quote = make_quote(self.size)
        self.order(address={"line1": "Elsewhere 1", "city": "Thrissur", "state": "Kerala", "pin": "680001"})
        first, second = Customer.objects.order_by("id")
        self.assertEqual(first.address_json["city"], "Kochi")  # untouched
        self.assertEqual(second.address_json["city"], "Thrissur")


class StatusTests(OrderFixture):
    def test_status_by_public_token(self):
        placed = self.order().data
        res = self.client.get(f"{URL}{placed['public_token']}/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.data["order_no"], res.data["status"], res.data["payment_status"], res.data["total"]),
                         (placed["order_no"], "new", "pending", "349.00"))
        import uuid
        self.assertEqual(self.client.get(f"{URL}{uuid.uuid4()}/").status_code, 404)


class GstSplitTests(TestCase):
    def test_price_and_gst_add_up_to_the_quoted_price(self):
        for gross in ("349.00", "1299.00", "99.00", "100.01", "2459.00", "7.77"):
            for pct in ("0", "5", "12", "18", "28"):
                with self.subTest(gross=gross, pct=pct):
                    net, gst = services.gst_split(Decimal(gross), Decimal(pct))
                    self.assertLessEqual(net + gst, Decimal(gross))
                    self.assertGreaterEqual(net + gst, Decimal(gross) - Decimal("0.01"))
                    self.assertEqual(gst, (net * Decimal(pct) / 100).quantize(Decimal("0.01"), "ROUND_HALF_UP"))


@override_settings(TURNSTILE_ALLOW_FAKE=True, TURNSTILE_SECRET="", PAYMENT_GATEWAY="fake", PAYMENT_ALLOW_FAKE=True,
                   PAYMENT_FAKE_FAIL=False)
class UnpaidOrderTests(OrderFixture):
    def test_unpaid_orders_are_cancelled_after_a_day_and_their_photos_let_go(self):
        stale = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        stale_quote = self.quote
        self.quote = make_quote(self.size)
        fresh = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        self.quote = make_quote(self.size)
        paid = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        day_ago = timezone.now() - datetime.timedelta(hours=25)
        SalesOrder.objects.filter(pk__in=[stale.pk, paid.pk]).update(placed_at=day_ago)
        SalesOrder.objects.filter(pk=paid.pk).update(payment_status="paid")

        result = services.cancel_unpaid_store_orders()

        self.assertEqual(result, {"cancelled": 1, "released": 1, "failed": 0})
        statuses = dict(SalesOrder.objects.values_list("pk", "status"))
        self.assertEqual((statuses[stale.pk], statuses[fresh.pk], statuses[paid.pk]), ("cancelled", "new", "new"))
        stale_quote.refresh_from_db()
        self.assertEqual(stale_quote.status, S.EXPIRED)
        self.assertAlmostEqual(stale_quote.expires_at, timezone.now() + datetime.timedelta(days=3),
                               delta=datetime.timedelta(minutes=1))  # grace for a late payment
        self.assertEqual(services.cancel_unpaid_store_orders(), {"cancelled": 0, "released": 0, "failed": 0})

    def test_a_released_quote_is_purged_after_the_grace(self):
        import tempfile

        from apps.core import storage
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET=""):
            storage.put_bytes(self.quote.photo_key, b"photo", "image/jpeg")
            order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
            SalesOrder.objects.filter(pk=order.pk).update(placed_at=timezone.now() - datetime.timedelta(hours=25))
            services.cancel_unpaid_store_orders()
            self.assertEqual(services.purge_store_quotes()["purged"], 0)  # not during the grace
            later = timezone.now() + datetime.timedelta(days=3, seconds=storage.link_lifetime() + 60)
            self.assertEqual(services.purge_store_quotes(now=later)["purged"], 1)
            self.quote.refresh_from_db()
            self.assertEqual(self.quote.photo_key, "")
            self.assertFalse(storage.exists("store/quotes/x/checked/photo.jpg"))

    def test_a_refunded_cancelled_order_without_units_lets_the_photo_go(self):
        order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        SalesOrder.objects.filter(pk=order.pk).update(status="cancelled", payment_status="refunded")
        self.assertEqual(services.cancel_unpaid_store_orders()["released"], 1)

    def test_an_order_paid_before_the_lock_is_not_cancelled(self):
        order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        SalesOrder.objects.filter(pk=order.pk).update(placed_at=timezone.now() - datetime.timedelta(hours=25))
        real_get = SalesOrder.objects.select_for_update

        def paid_meanwhile():
            SalesOrder.objects.filter(pk=order.pk).update(payment_status="paid")
            return real_get()
        with mock.patch.object(SalesOrder.objects, "select_for_update", side_effect=paid_meanwhile):
            result = services.cancel_unpaid_store_orders()
        self.assertEqual(result["cancelled"], 0)
        order.refresh_from_db()
        self.assertEqual(order.status, "new")

    def test_a_staff_cancel_of_an_unpaid_order_also_lets_the_photo_go(self):
        order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        from apps.sales import services as sales
        sales.cancel_order(actor=None, order_id=order.pk)
        self.assertEqual(services.cancel_unpaid_store_orders()["released"], 1)
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, S.EXPIRED)
