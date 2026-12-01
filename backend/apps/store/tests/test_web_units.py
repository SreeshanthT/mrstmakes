"""A paid web order's lithophane units come from its quote, already approved (docs/04; #177)."""
import datetime

from django.utils import timezone

from apps.core import storage
from apps.fulfilment import services as fulfilment
from apps.fulfilment.models import LithophaneUnit
from apps.production.services import plannable_units
from apps.sales.models import SalesOrder
from apps.store.models import LithophaneQuote

from .test_razorpay_hook import PAID_TS, HookFixture, event

PHOTO, PREVIEW = "store/quotes/x/checked/photo.jpg", "store/quotes/x/checked/preview.png"
MODEL, SLICED = "store/quotes/x/checked/model.stl", "store/quotes/x/checked/sliced.gcode.3mf"


class WebUnitTests(HookFixture):
    def setUp(self):
        super().setUp()  # storage in a temporary folder, with the quote's photo
        for key, data in ((PREVIEW, b"preview"), (MODEL, b"model"), (SLICED, b"sliced")):
            storage.put_bytes(key, data)
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(
            preview_key=PREVIEW, stl_key=MODEL, sliced_3mf_key=SLICED,
            params={"crop": [0, 0, 600, 900], "brightness": 0.1, "contrast": 1.2})

    def pay(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.post(event("payment.captured", self.ref))

    def test_paying_creates_an_approved_unit_from_the_quote(self):
        self.pay()
        unit = LithophaneUnit.objects.get()
        self.quote.refresh_from_db()
        self.assertEqual((unit.status, unit.quote, unit.size), ("approved", self.quote, "10 x 15 cm"))
        self.assertEqual(unit.params, {"crop": [0, 0, 600, 900], "brightness": 0.1, "contrast": 1.2})
        self.assertEqual(int(unit.approved_at.timestamp()), PAID_TS)  # approved when paid
        self.assertIsNotNone(unit.consent_at)
        # the unit's own copies; the quote let go of its images and keeps what the printer needs
        self.assertEqual((unit.photo_key, unit.preview_key),
                         (f"lithophane/{unit.unit_code}/photo.jpg", f"lithophane/{unit.unit_code}/preview.png"))
        self.assertEqual(storage.read_bytes(unit.photo_key), b"photo")
        self.assertEqual(storage.read_bytes(unit.preview_key), b"preview")
        self.assertEqual((self.quote.photo_key, self.quote.preview_key), ("", ""))
        self.assertFalse(storage.exists(PHOTO) or storage.exists(PREVIEW))
        self.assertEqual((self.quote.stl_key, self.quote.sliced_3mf_key), (MODEL, SLICED))
        self.assertTrue(storage.exists(SLICED))

    def test_the_unit_can_go_straight_onto_a_plate(self):
        self.pay()
        unit = LithophaneUnit.objects.get()
        self.assertEqual(list(plannable_units(self.size.product_id)), [unit])

    def test_a_quote_without_a_preview(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(preview_key="")
        self.pay()
        unit = LithophaneUnit.objects.get()
        self.assertEqual((unit.status, unit.preview_key), ("approved", ""))

    def test_retention_deletes_the_photo_and_the_quote_model(self):
        self.pay()
        unit = LithophaneUnit.objects.get()
        photo, preview = unit.photo_key, unit.preview_key
        SalesOrder.objects.filter(pk=unit.order_item.order_id).update(status="cancelled")
        result = fulfilment.purge_lithophane_photos(now=timezone.now() + datetime.timedelta(days=1))
        self.assertEqual(result, {"purged": 1, "failed": 0})
        self.assertFalse(storage.exists(photo) or storage.exists(preview))
        self.assertFalse(storage.exists(MODEL) or storage.exists(SLICED))  # the model is the photo in relief
        self.quote.refresh_from_db()
        self.assertEqual((self.quote.stl_key, self.quote.sliced_3mf_key), ("", ""))

    def test_a_whatsapp_order_still_waits_for_its_photo(self):
        from apps.sales import services as sales
        from apps.sales.models import Channel, Customer
        order = sales.create_order(
            actor=None, channel=Channel.objects.get(code="whatsapp"), customer=Customer.objects.create(name="W"),
            items=[{"product": self.size.product, "qty": 2, "unit_price": 500}])
        sales.confirm_order(actor=None, order_id=order.pk)
        units = LithophaneUnit.objects.filter(order_item__order=order)
        self.assertEqual(sorted(u.status for u in units), ["awaiting_photo", "awaiting_photo"])
        self.assertTrue(all(u.quote is None and u.photo_key == "" for u in units))

    def test_a_quote_whose_photo_is_gone_keeps_the_payment_and_alerts(self):
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(photo_key="")
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.pay()
        self.assertIn("could not be confirmed", logs.output[0])
        order = SalesOrder.objects.get(order_no=self.placed["order_no"])
        self.assertEqual((order.payment_status, order.status), ("paid", "new"))
        self.assertFalse(LithophaneUnit.objects.exists())
