"""A paid web order's lithophane units come from its quote, already approved (docs/04; #177)."""
import datetime
import json
from unittest import mock

from django.utils import timezone

from apps.core import storage
from apps.fulfilment import services as fulfilment
from apps.fulfilment.models import LithophaneUnit
from apps.production.services import plannable_units
from apps.sales.models import SalesOrder
from apps.store.models import LithophaneQuote

from .test_razorpay_hook import PAID_TS, HookFixture, event

BUILT_WITH = {"min_mm": "0.80", "max_mm": "3.00", "border_mm": "3.0"}  # recorded by the slice


class WebUnitFixture(HookFixture):
    """A paid-for web order's quote with its files in temporary storage."""

    def setUp(self):
        super().setUp()  # storage in a temporary folder
        from apps.core.tests.factories import batches_by_hand

        batches_by_hand()  # these tests plan the plates themselves
        folder = f"store/quotes/{self.quote.token}/checked"  # the real layout: the token is in every key
        self.PHOTO, self.PREVIEW = f"{folder}/photo.jpg", f"{folder}/preview.png"
        self.MODEL, self.SLICED = f"{folder}/model.stl", f"{folder}/sliced.gcode.3mf"
        for key, data in ((self.PHOTO, b"photo"), (self.PREVIEW, b"preview"), (self.MODEL, b"model"),
                          (self.SLICED, b"sliced")):
            storage.put_bytes(key, data)
        LithophaneQuote.objects.filter(pk=self.quote.pk).update(
            photo_key=self.PHOTO, preview_key=self.PREVIEW, stl_key=self.MODEL, sliced_3mf_key=self.SLICED,
            slice_profiles={"machine": 1, "process": 2, "filament": 3},
            params={"crop": [0, 0, 600, 900], "brightness": 0.1, "contrast": 1.2, "thickness": BUILT_WITH})

    def pay(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.post(event("payment.captured", self.ref))


class WebUnitTests(WebUnitFixture):
    def test_paying_creates_an_approved_unit_from_the_quote(self):
        self.pay()
        unit = LithophaneUnit.objects.get()
        self.quote.refresh_from_db()
        self.assertEqual((unit.status, unit.quote, unit.size), ("approved", self.quote, "10 x 15 cm"))
        self.assertEqual(unit.params, {"crop": [0, 0, 600, 900], "brightness": 0.1, "contrast": 1.2,
                                       "thickness": BUILT_WITH})
        self.assertEqual(unit.print_file_key, f"lithophane/{unit.unit_code}/{unit.unit_code}.gcode.3mf")
        self.assertEqual(storage.read_bytes(unit.print_file_key), b"sliced")
        self.assertEqual(unit.slice_profiles, {"machine": 1, "process": 2, "filament": 3})  # the quote's (#237)
        self.assertEqual(int(unit.approved_at.timestamp()), PAID_TS)  # approved when paid
        self.assertIsNotNone(unit.consent_at)
        # the unit's own copies; the quote let go of its images and keeps what the printer needs
        self.assertEqual((unit.photo_key, unit.preview_key),
                         (f"lithophane/{unit.unit_code}/photo.jpg", f"lithophane/{unit.unit_code}/preview.png"))
        self.assertEqual(storage.read_bytes(unit.photo_key), b"photo")
        self.assertEqual(storage.read_bytes(unit.preview_key), b"preview")
        self.assertEqual((self.quote.photo_key, self.quote.preview_key), ("", ""))
        self.assertFalse(storage.exists(self.PHOTO) or storage.exists(self.PREVIEW))
        self.assertEqual((self.quote.stl_key, self.quote.sliced_3mf_key), (self.MODEL, self.SLICED))
        self.assertTrue(storage.exists(self.SLICED))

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
        self.assertFalse(storage.exists(self.MODEL) or storage.exists(self.SLICED))  # the model is the photo in relief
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

    def test_consent_is_the_quotes(self):
        self.pay()
        self.quote.refresh_from_db()
        self.assertEqual(LithophaneUnit.objects.get().consent_at, self.quote.consent_at)

    def test_a_failed_copy_leaves_no_photo_behind(self):
        real = storage.read_bytes

        def broken(key):
            if key == self.PREVIEW:
                raise OSError("storage hiccup")
            return real(key)
        with mock.patch("apps.core.storage.read_bytes", side_effect=broken), \
                self.assertLogs("apps.core.alerts", "ERROR"):
            self.pay()
        self.assertFalse(LithophaneUnit.objects.exists())
        from pathlib import Path

        from django.conf import settings
        left = list((Path(settings.MEDIA_ROOT) / "lithophane").rglob("*.*"))
        self.assertEqual(left, [])  # the copy made before the failure is gone
        self.assertTrue(storage.exists(self.PHOTO))  # the quote keeps its own, for a later confirm

    def test_a_missing_photo_file_is_quote_photo_missing(self):
        from apps.core.exceptions import DomainError
        from apps.sales import services as sales
        storage.delete(self.PHOTO)
        order = SalesOrder.objects.get(order_no=self.placed["order_no"])
        with self.assertRaises(DomainError) as ctx:
            sales.confirm_order(actor=None, order_id=order.pk)
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("quote_photo_missing", 409))

    def test_the_quote_files_go_with_the_last_units_photo(self):
        from apps.sales.models import OrderItem
        OrderItem.objects.filter(order__order_no=self.placed["order_no"]).update(qty=2)
        self.pay()
        first, second = LithophaneUnit.objects.order_by("id")
        self.assertNotEqual(first.photo_key, second.photo_key)
        LithophaneUnit.objects.filter(pk=first.pk).update(photo_deleted_at=timezone.now())  # purged already
        SalesOrder.objects.filter(order_no=self.placed["order_no"]).update(status="cancelled")
        self.assertTrue(storage.exists(self.MODEL))
        fulfilment.purge_lithophane_photos(now=timezone.now() + datetime.timedelta(days=1))
        self.assertFalse(storage.exists(self.MODEL) or storage.exists(self.SLICED))

    def test_a_storage_failure_keeps_every_key_for_the_next_night(self):
        self.pay()
        unit = LithophaneUnit.objects.get()
        SalesOrder.objects.filter(pk=unit.order_item.order_id).update(status="cancelled")
        real = storage.delete

        def broken(key):
            if key == self.SLICED:
                raise OSError("storage down")
            return real(key)
        with mock.patch("apps.core.storage.delete", side_effect=broken), \
                self.assertLogs("apps.core.alerts", "ERROR"):
            result = fulfilment.purge_lithophane_photos(now=timezone.now() + datetime.timedelta(days=1))
        self.assertEqual(result, {"purged": 0, "failed": 1})
        unit.refresh_from_db()
        self.quote.refresh_from_db()
        self.assertIsNone(unit.photo_deleted_at)
        self.assertEqual(self.quote.sliced_3mf_key, self.SLICED)
        fulfilment.purge_lithophane_photos(now=timezone.now() + datetime.timedelta(days=1))  # next night
        self.quote.refresh_from_db()
        self.assertEqual(self.quote.sliced_3mf_key, "")

    def test_a_late_payment_on_a_cancelled_order_with_units_says_where_the_photo_is(self):
        from apps.sales import services as sales
        order = SalesOrder.objects.get(order_no=self.placed["order_no"])
        sales.confirm_order(actor=None, order_id=order.pk)  # staff confirmed it by hand, unpaid
        sales.cancel_order(actor=None, order_id=order.pk)
        with self.assertLogs("apps.core.alerts", "ERROR") as logs:
            self.pay()
        self.assertIn("held by LP-", logs.output[0])


class WebUnitApiTests(WebUnitFixture):
    """GET /lithophane/ for staff: where a unit came from, and the print file of a web unit (#180)."""

    def setUp(self):
        super().setUp()
        from apps.core.tests.factories import make_user
        self.pay()
        self.unit = LithophaneUnit.objects.get()
        self.client.force_authenticate(make_user("owner-180"))

    def test_a_web_unit_shows_its_settings_and_print_file(self):
        data = self.client.get(f"/api/v1/lithophane/{self.unit.pk}/").data
        self.assertEqual(data["source"], "store")
        self.assertEqual(data["params"]["crop"], [0, 0, 600, 900])
        self.assertEqual(data["thickness"], BUILT_WITH)
        self.size.max_thickness_mm = "3.20"  # the size changes later: what this unit was built with does not
        self.size.save()
        self.assertEqual(self.client.get(f"/api/v1/lithophane/{self.unit.pk}/").data["thickness"], BUILT_WITH)
        self.assertIn(f"{self.unit.unit_code}.gcode.3mf", data["sliced_3mf_url"])  # named after the unit
        link = data["sliced_3mf_url"]
        self.assertTrue(link)
        from urllib.parse import urlsplit
        parts = urlsplit(link)
        self.client.force_authenticate(None)  # the link itself needs no login, like the photo's
        res = self.client.get(f"{parts.path}?{parts.query}")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(b"".join(res.streaming_content) if res.streaming else res.content, b"sliced")

    def test_no_key_or_quote_token_is_ever_sent(self):
        body = json.dumps(self.client.get(f"/api/v1/lithophane/{self.unit.pk}/").data, default=str)
        self.quote.refresh_from_db()
        self.assertNotIn(str(self.quote.token), body)  # not even inside a link
        self.assertNotIn("store/quotes", body)
        self.assertNotIn("_key", body)
        order = self.client.get(f"/api/v1/orders/{self.unit.order_item.order_id}/").data
        self.assertNotIn(str(self.quote.token), json.dumps(order, default=str))  # nor the order's reference

    def test_the_print_file_link_goes_with_the_photo(self):
        SalesOrder.objects.filter(pk=self.unit.order_item.order_id).update(status="cancelled")
        fulfilment.purge_lithophane_photos(now=timezone.now() + datetime.timedelta(days=1))
        data = self.client.get(f"/api/v1/lithophane/{self.unit.pk}/").data
        self.assertIsNone(data["sliced_3mf_url"])
        self.assertEqual(data["source"], "store")
        self.assertFalse(storage.exists(f"lithophane/{self.unit.unit_code}/{self.unit.unit_code}.gcode.3mf"))

    def test_a_whatsapp_unit_has_no_print_file(self):
        from apps.sales import services as sales
        from apps.sales.models import Channel, Customer
        order = sales.create_order(
            actor=None, channel=Channel.objects.get(code="whatsapp"), customer=Customer.objects.create(name="W"),
            items=[{"product": self.size.product, "qty": 1, "unit_price": 500}])
        sales.confirm_order(actor=None, order_id=order.pk)
        unit = LithophaneUnit.objects.get(order_item__order=order)
        data = self.client.get(f"/api/v1/lithophane/{unit.pk}/").data
        self.assertEqual((data["source"], data["sliced_3mf_url"], data["thickness"], data["params"]),
                         ("whatsapp", None, None, {}))
        listed = {row["id"]: row["source"] for row in self.client.get("/api/v1/lithophane/").data["results"]}
        self.assertEqual((listed[unit.pk], listed[self.unit.pk]), ("whatsapp", "store"))
