"""A priced honeycomb quote becomes a website order and, once paid, a unit ready to print (#249). Both payment
modes: offline (recorded by staff) and online (the fake Razorpay webhook)."""
import datetime
import json
import tempfile
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core import storage
from apps.core.models import Setting
from apps.core.tests.factories import batches_by_hand, make_user
from apps.honeycomb.models import FrameSize, HoneycombQuote, HoneycombUnit
from apps.sales.models import OrderItem, SalesOrder
from apps.store import services as store
from apps.store.tests.helpers import sign_in

ORDERS = "/api/v1/store/orders/"
PNG = b"\x89PNG\r\n\x1a\n" + b"rest of the canvas"


@override_settings(TURNSTILE_ALLOW_FAKE=True, TURNSTILE_SECRET="", PAYMENT_GATEWAY="fake", PAYMENT_ALLOW_FAKE=True,
                   PAYMENT_FAKE_FAIL=False, RAZORPAY_WEBHOOK_SECRET="", RAZORPAY_KEY_SECRET="")
class CheckoutFixture(APITestCase):
    payment_mode = "offline"

    def setUp(self):
        batches_by_hand()  # pieces move by hand here; test_auto_batches covers the automatic plates
        cache.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        Setting.objects.update_or_create(key="store_gst_pct", defaults={"value": "18"})
        Setting.objects.update_or_create(key="store_payment_mode", defaults={"value": self.payment_mode})
        self.frame = FrameSize.objects.get(name="Large", shape="rect", style="honeycomb")
        self.quote = self.priced_quote()
        self.account = sign_in(self.client)  # ordering needs a signed-in account (#337)

    def priced_quote(self, **over):
        now = timezone.now()
        fields = dict(status="priced", frame=self.frame, frame_spec=self.frame.spec(), settings={"detail": 3},
                      est_price=Decimal("2799.00"), final_price=Decimal("2999.00"), final_grams=Decimal("180"),
                      final_minutes=600, price_accepted_at=now, consent_at=now, slice_profiles={"process": 1},
                      expires_at=now + datetime.timedelta(hours=48))
        fields.update(over)
        quote = HoneycombQuote.objects.create(**fields)
        folder = f"store/honeycomb/{quote.token}"
        quote.photo_key = storage.put_bytes(f"{folder}/checked/photo.jpg", b"photo")
        quote.prepared_key = storage.put_bytes(f"{folder}/checked/prepared.png", b"prepared")
        quote.client_preview_key = storage.put_bytes(f"{folder}/preview.png", PNG)  # what the browser PUT
        quote.stl_zip_key = storage.put_bytes(f"{folder}/checked/price-1/parts.zip", b"zip")
        quote.sliced_keys = {
            name: storage.put_bytes(f"{folder}/checked/price-1/sliced/{name[:-4]}.gcode.3mf", name.encode())
            for name in ("HC_panel_top.stl", "HC_panel_bottom.stl", "HC_joiner_x2.stl")}
        quote.save()
        return quote

    def body(self, quote=None, **over):
        return {"quote": str((quote or self.quote).token), "name": "Anu Thomas", "phone": "9847012345",
                "email": "anu@example.com", "photo_consent": True, "turnstile_token": "test-pass",
                "address": {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"},
                **over}

    def order(self, quote=None, **over):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(ORDERS, self.body(quote, **over), format="json")


@mock.patch("apps.store.tasks.send_order_received.delay")
class OfflineCheckoutTests(CheckoutFixture):
    def test_a_priced_quote_becomes_an_order_and_record_payment_makes_a_built_unit(self, _received):
        res = self.order()
        self.assertEqual(res.status_code, 201, res.data)
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        self.assertEqual((order.channel_order_ref, order.payment_mode), (f"H{self.quote.pk}", "offline"))
        # the quoted price holds the GST; when no net price adds up to it to the paisa, the closest one below
        self.assertTrue(Decimal("2998.99") <= order.total <= Decimal("2999.00"), order.total)
        item = OrderItem.objects.get(order=order)
        self.assertEqual((item.product, item.honeycomb_quote, item.store_quote), (self.frame.product, self.quote, None))
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, "ordered")
        self.assertEqual(storage.read_bytes(self.quote.client_preview_key), PNG)  # sealed under checked/
        self.assertFalse(storage.exists(f"store/honeycomb/{self.quote.token}/preview.png"))
        # staff record the payment taken on WhatsApp: confirmed, and the unit takes over the print files
        self.client.force_authenticate(make_user())
        with mock.patch("apps.store.tasks.send_order_confirmation.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            paid = self.client.post(f"/api/v1/orders/{order.pk}/record-payment/",
                                    {"method": "upi", "reference": "UPI 1"}, format="json")
        self.assertEqual(paid.status_code, 200, paid.data)
        unit = HoneycombUnit.objects.get(order_item=item)
        self.assertEqual((unit.status, unit.quote, unit.settings, unit.slice_profiles),
                         ("built", self.quote, {"detail": 3}, {"process": 1}))
        self.assertTrue(unit.unit_code.startswith("HC-"))
        for key, data in ((unit.photo_key, b"photo"), (unit.prepared_key, b"prepared"),
                          (unit.client_preview_key, PNG), (unit.stl_zip_key, b"zip")):
            self.assertTrue(key.startswith(f"honeycomb/{unit.unit_code}/"), key)
            self.assertEqual(storage.read_bytes(key), data)
        self.assertEqual(sorted(unit.sliced_keys), ["HC_joiner_x2.stl", "HC_panel_bottom.stl", "HC_panel_top.stl"])
        self.assertEqual(storage.read_bytes(unit.sliced_keys["HC_joiner_x2.stl"]), b"HC_joiner_x2.stl")
        # the quote let go of its files: the unit holds the only copies
        self.quote.refresh_from_db()
        self.assertEqual((self.quote.photo_key, self.quote.stl_zip_key, self.quote.sliced_keys), ("", "", {}))
        self.assertFalse(storage.exists(f"store/honeycomb/{self.quote.token}/checked/photo.jpg"))
        from apps.honeycomb.models import HoneycombUnit as Unit

        self.assertEqual(Unit.objects.count(), 1)
        from apps.fulfilment.models import LithophaneUnit

        self.assertFalse(LithophaneUnit.objects.exists())  # a honeycomb item makes no lithophane unit

    def test_placing_again_with_the_same_details_returns_the_same_order(self, _received):
        first = self.order().data
        again = self.order()
        self.assertEqual((again.status_code, again.data["order_no"]), (200, first["order_no"]))

    def test_only_a_priced_and_accepted_quote_can_be_ordered(self, _received):
        not_accepted = self.priced_quote(price_accepted_at=None)
        res = self.order(not_accepted)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "price_not_accepted"))
        ready = self.priced_quote(status="ready", final_price=None)
        self.assertEqual(self.order(ready).data["error"]["code"], "quote_not_ready")
        test = self.priced_quote(is_test=True)
        self.assertEqual(self.order(test).status_code, 404)
        self.assertFalse(SalesOrder.objects.exists())

    def test_a_preview_that_is_not_a_png_or_too_big_is_dropped(self, _received):
        storage.put_bytes(self.quote.client_preview_key, b"not a png")
        self.order()
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.client_preview_key, "")
        other = self.priced_quote()
        with mock.patch("apps.honeycomb.services.MAX_PREVIEW_BYTES", 5):
            self.order(other)
        other.refresh_from_db()
        self.assertEqual(other.client_preview_key, "")

    def test_cancelling_before_print_cancels_the_unit_but_not_while_printing(self, _received):
        order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        from apps.sales import services as sales

        with mock.patch("apps.store.tasks.send_order_confirmation.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=make_user(), order_id=order.pk, method="cash")
        unit = HoneycombUnit.objects.get()
        HoneycombUnit.objects.filter(pk=unit.pk).update(status="printing")
        with self.assertRaises(Exception) as ctx:
            sales.cancel_order(actor=None, order_id=order.pk)
        self.assertEqual(ctx.exception.code, "units_in_production")
        HoneycombUnit.objects.filter(pk=unit.pk).update(status="built")
        sales.cancel_order(actor=None, order_id=order.pk)
        unit.refresh_from_db()
        self.assertEqual(unit.status, "cancelled")

    def test_an_unpaid_order_cancelled_lets_its_quote_go(self, _received):
        order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        Setting.objects.update_or_create(key="store_offline_unpaid_days", defaults={"value": "7"})
        SalesOrder.objects.filter(pk=order.pk).update(placed_at=timezone.now() - datetime.timedelta(days=8))
        result = store.cancel_unpaid_store_orders()
        self.assertEqual((result["cancelled"], result["released"]), (1, 1))
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, "expired")


class OnlineCheckoutTests(CheckoutFixture):
    payment_mode = "razorpay"

    def test_the_fake_razorpay_payment_makes_a_built_unit(self):
        from apps.sales.payments import fake

        placed = self.order().data
        self.assertTrue(placed["razorpay_order_id"].startswith("order_FAKE"))
        payload = {"entity": "event", "event": "payment.captured", "created_at": 1764000000,
                   "payload": {"payment": {"entity": {
                       "id": "pay_1", "entity": "payment", "amount": placed["amount"], "currency": "INR", "status": "captured",
                       "captured": True, "created_at": 1764000000, "order_id": placed["razorpay_order_id"]}}}}
        body = json.dumps(payload).encode()
        with mock.patch("apps.store.tasks.send_order_confirmation.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            res = self.client.generic("POST", "/api/v1/hooks/razorpay/", body, content_type="application/json",
                                      HTTP_X_RAZORPAY_EVENT_ID="evt_h1", HTTP_X_RAZORPAY_SIGNATURE=fake.sign_webhook(body))
        self.assertEqual(res.status_code, 200, getattr(res, "data", res.content))
        order = SalesOrder.objects.get(order_no=placed["order_no"])
        self.assertEqual(order.payment_status, "paid")
        unit = HoneycombUnit.objects.get(order_item__order=order)
        self.assertEqual(unit.status, "built")
        self.assertEqual(len(unit.sliced_keys), 3)


@mock.patch("apps.store.tasks.send_order_received.delay")
class PaidAfterCancelTests(CheckoutFixture):
    def test_a_cancelled_unpaid_order_paid_after_all_takes_its_quote_back(self, _received):
        from apps.sales import services as sales

        order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        Setting.objects.update_or_create(key="store_offline_unpaid_days", defaults={"value": "7"})
        SalesOrder.objects.filter(pk=order.pk).update(placed_at=timezone.now() - datetime.timedelta(days=8))
        store.cancel_unpaid_store_orders()
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, "expired")
        self.assertEqual(sales._keep_quote_photo(SalesOrder.objects.get(pk=order.pk)),
                         "its photo is kept until you decide")
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.status, "ordered")  # back from the purge

    def test_a_unit_holding_the_photo_is_named(self, _received):
        from apps.sales import services as sales

        order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        with mock.patch("apps.store.tasks.send_order_confirmation.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=make_user(), order_id=order.pk, method="cash")
        unit = HoneycombUnit.objects.get()
        self.assertIn(unit.unit_code, sales._keep_quote_photo(SalesOrder.objects.get(pk=order.pk)))

    def test_a_reused_unit_folder_holds_only_this_units_files(self, _received):
        storage.put_bytes("honeycomb/HC-0001/photo.png", b"left by a rolled-back attempt")
        from apps.sales import services as sales

        order = SalesOrder.objects.get(order_no=self.order().data["order_no"])
        with mock.patch("apps.store.tasks.send_order_confirmation.delay"), \
                self.captureOnCommitCallbacks(execute=True):
            sales.record_manual_payment(actor=make_user(), order_id=order.pk, method="cash")
        self.assertEqual(HoneycombUnit.objects.get().unit_code, "HC-0001")
        self.assertFalse(storage.exists("honeycomb/HC-0001/photo.png"))


@mock.patch("apps.store.tasks.send_order_received.delay")
class OrderPrintDetailTests(CheckoutFixture):
    """#334: a made-to-order line on the order page: what was sliced, and the Owner sees the price steps."""

    def test_the_order_shows_the_print_and_the_owner_the_breakdown(self, _received):
        from apps.production.models import SlicerProfile

        version = SlicerProfile.objects.filter(kind="process").first().current
        steps = {"filament": "162.00", "electricity": "16.00", "suggested_price": "2999.00"}
        HoneycombQuote.objects.filter(pk=self.quote.pk).update(price_steps=steps,
                                                               slice_profiles={"process": version.pk},
                                                               settings={"detail": 3, "style": "duo"})
        res = self.order()
        self.assertEqual(res.status_code, 201, res.data)
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        self.client.force_authenticate(make_user())
        line = self.client.get(f"/api/v1/orders/{order.pk}/").data["items"][0]
        self.assertEqual({k: line["print"][k] for k in ("kind", "size", "style", "grams", "minutes", "panels")},
                         {"kind": "honeycomb", "size": "Large", "style": "duo", "grams": "180.00", "minutes": 600,
                          "panels": 2})
        self.assertEqual(line["print"]["profiles"], [{"kind": "process", "profile": version.profile_id,
                                                      "name": version.profile.name, "number": version.number}])
        self.assertEqual((line["print"]["price_steps"], line["print"]["sold_at"]), (steps, "2999.00"))
        # without core.view_costs: the print, no money
        self.client.force_authenticate(make_user("support", role="Support"))
        line = self.client.get(f"/api/v1/orders/{order.pk}/").data["items"][0]
        self.assertEqual(line["print"]["grams"], "180.00")
        self.assertNotIn("price_steps", line["print"])
        self.assertNotIn("sold_at", line["print"])
