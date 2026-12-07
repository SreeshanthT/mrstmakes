"""Ready-made designs in the store: the list and design quotes (docs/06 "GET /store/designs/"; #185)."""
import json
import tempfile
from decimal import Decimal

from django.test import override_settings

from apps.catalog.models import DesignSlice, Product
from apps.core import storage
from apps.fulfilment.models import LithophaneUnit
from apps.sales.models import OrderItem
from apps.store.models import LithophaneQuote

from .test_orders import OrderFixture
from .test_razorpay_hook import event

DESIGNS, QUOTES = "/api/v1/store/designs/", "/api/v1/store/lithophane/quotes/"


class DesignFixture(OrderFixture):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="", RAZORPAY_WEBHOOK_SECRET="",
                                     RAZORPAY_KEY_SECRET="")
        override.enable()
        self.addCleanup(override.disable)
        super().setUp()
        self.design = self.make_design("LITHO-STAR", "Starry night")
        self.slice = self.make_slice(self.design, price_override=Decimal("499.00"))

    def make_design(self, sku, name, **kw):
        design = Product.objects.create(sku=sku, name=name, category="lithophane", tracking_level="unit",
                                        is_design=True, design_image_key=f"catalog/designs/{sku}/art.png",
                                        store_description="A night sky, softly lit.", **kw)
        storage.put_bytes(design.design_image_key, b"artwork", "image/png")
        Product.objects.filter(pk=design.pk).update(store_published=kw.get("store_published", True))
        design.refresh_from_db()
        return design

    def make_slice(self, design, size=None, **kw):
        key = f"catalog/designs/{design.sku}/slices/1-1.gcode.3mf"
        storage.put_bytes(key, b"print file")
        fields = dict(product=design, size=size or self.size, status="ready", grams=Decimal("42.00"), minutes=160,
                      suggested_price=Decimal("399.00"), sliced_3mf_key=key,
                      params={"thickness": {"min_mm": "0.80", "max_mm": "3.00", "border_mm": "3.0"}},
                      slice_profiles={"machine": 1, "process": 2, "filament": 3})
        fields.update(kw)
        return DesignSlice.objects.create(**fields)

    def design_quote(self, **over):
        body = {"design": self.design.pk, "size": self.size.pk, "turnstile_token": "test-pass", **over}
        return self.client.post(QUOTES, body, format="json")


class DesignListTests(DesignFixture):
    def test_only_designs_on_sale_with_a_ready_size_are_listed(self):
        self.make_design("LITHO-DRAFT", "Not published", store_published=False)
        unsliced = self.make_design("LITHO-NEW", "Not sliced yet")
        self.make_slice(unsliced, status="slicing", grams=None, minutes=None, suggested_price=None)
        hidden = self.make_design("LITHO-OFF", "Inactive", active=False)
        self.make_slice(hidden)
        data = self.client.get(DESIGNS).data
        self.assertEqual([d["name"] for d in data], ["Starry night"])
        design = data[0]
        self.assertEqual(design["description"], "A night sky, softly lit.")
        self.assertTrue(design["image_url"])
        self.assertEqual(design["sizes"], [{"size": {"id": self.size.pk, "name": "10 x 15 cm", "width_mm": "100.0",
                                                     "height_mm": "150.0", "orientation": "portrait",
                                                     "addon_name": ""},
                                            "price": "499.00", "stock": None}])  # the override wins; none printed ahead

    def test_no_costs_or_keys(self):
        text = json.dumps(self.client.get(DESIGNS).data)
        for word in ("grams", "minutes", "suggested", "_key", "sliced", "slices/"):
            self.assertNotIn(word, text)

    def test_a_retired_size_is_not_offered(self):
        from apps.catalog import services as catalog
        catalog.update_size(actor=None, size_id=self.size.pk, active=False)
        self.assertEqual(self.client.get(DESIGNS).data, [])


class DesignQuoteTests(DesignFixture):
    def test_a_design_quote_is_ready_at_once(self):
        res = self.design_quote()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["status"], res.data["final_price"], res.data["needs_acceptance"]),
                         ("ready", "499.00", False))
        quote = LithophaneQuote.objects.get(token=res.data["token"])
        self.assertEqual((quote.design, quote.size, quote.final_grams, quote.final_minutes),
                         (self.design, self.size, Decimal("42.00"), 160))
        self.assertIsNotNone(quote.price_accepted_at)
        # its own copies, so the quote purge and the unit's retention never touch the design's files
        self.assertTrue(quote.photo_key.startswith(f"store/quotes/{quote.token}/checked/"))
        self.assertEqual(storage.read_bytes(quote.photo_key), b"artwork")
        self.assertEqual(storage.read_bytes(quote.sliced_3mf_key), b"print file")

    def test_designs_not_on_sale_are_404(self):
        draft = self.make_design("LITHO-DRAFT", "Draft", store_published=False)
        self.make_slice(draft)
        other_size = self.size.__class__.objects.create(name="15 x 20 cm", width_mm=150, height_mm=200,
                                                         product=self.size.product)
        for over in ({"design": 999999}, {"design": draft.pk}, {"size": other_size.pk}):
            with self.subTest(over):
                self.assertEqual(self.design_quote(**over).status_code, 404)
        self.assertFalse(LithophaneQuote.objects.filter(design__isnull=False).exists())

    @override_settings(TURNSTILE_ALLOW_FAKE=False)
    def test_turnstile_is_required(self):
        self.assertEqual(self.design_quote().status_code, 400)


class DesignOrderTests(DesignFixture):
    def test_ordering_a_design_makes_an_approved_unit_on_the_design_product(self):
        from apps.catalog.models import DesignSlice
        from apps.core.tests.factories import make_user

        steps = {"filament": "40.00", "suggested_price": "499.00"}
        DesignSlice.objects.filter(product=self.design).update(price_steps=steps)
        token = self.design_quote().data["token"]
        placed = self.order(quote=token).data
        item = OrderItem.objects.get(order__order_no=placed["order_no"])
        self.assertEqual((item.product, placed["total"]), (self.design, "499.00"))
        # the slice's steps go with the quote, and the order page shows the line's print (#334)
        self.assertEqual(item.store_quote.price_steps, steps)
        self.client.force_authenticate(make_user("owner-334"))
        line = self.client.get(f"/api/v1/orders/{item.order_id}/").data["items"][0]["print"]
        self.assertEqual((line["kind"], line["size"], line["style"], line["panels"], line["price_steps"]),
                         ("lithophane", item.store_quote.size.name, None, 1, steps))
        self.client.force_authenticate(None)
        from apps.sales.payments import fake
        body = json.dumps(event("payment.captured", placed["razorpay_order_id"], amount=49900)).encode()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.generic("POST", "/api/v1/hooks/razorpay/", body, content_type="application/json",
                                HTTP_X_RAZORPAY_EVENT_ID="evt_d", HTTP_X_RAZORPAY_SIGNATURE=fake.sign_webhook(body))
        unit = LithophaneUnit.objects.get(order_item=item)
        self.assertEqual((unit.status, unit.order_item.product), ("approved", self.design))
        self.assertEqual(storage.read_bytes(unit.photo_key), b"artwork")
        self.assertEqual(storage.read_bytes(unit.print_file_key), b"print file")
        self.assertEqual(unit.slice_profiles, {"machine": 1, "process": 2, "filament": 3})  # the slice's (#237)
        self.assertTrue(storage.exists(self.design.design_image_key))  # the design keeps its own artwork


class DesignQuoteDetailTests(DesignFixture):
    def test_the_quote_says_which_design_and_holds_no_key_or_consent(self):
        token = self.design_quote().data["token"]
        view = self.client.get(f"{QUOTES}{token}/").data
        self.assertEqual(view["design"], {"id": self.design.pk, "name": "Starry night"})
        quote = LithophaneQuote.objects.get(token=token)
        self.assertEqual(set(quote.params), {"design", "thickness"})  # no storage key from the slice
        self.assertIsNone(quote.consent_at)  # no photo of theirs: checkout records consent for the order
        photo = self.client.get(f"{QUOTES}{self.quote.token}/").data
        self.assertIsNone(photo["design"])

    def test_photo_steps_do_not_apply_to_a_design_quote(self):
        token = self.design_quote().data["token"]
        for step in ("submit", "upload-links"):
            with self.subTest(step):
                res = self.client.post(f"{QUOTES}{token}/{step}/")
                self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
        self.assertEqual(self.client.post(f"{QUOTES}{token}/accept/").status_code, 200)

    def test_a_failed_copy_leaves_no_file_and_no_quote(self):
        from pathlib import Path
        from unittest import mock

        from django.conf import settings
        real = storage.put_bytes

        def broken(key, data, content_type="application/octet-stream"):
            if key.endswith(".3mf"):
                raise OSError("storage hiccup")
            return real(key, data, content_type)
        with mock.patch("apps.core.storage.put_bytes", side_effect=broken), self.assertRaises(OSError):
            self.design_quote()
        self.assertFalse(LithophaneQuote.objects.filter(design__isnull=False).exists())
        left = [p for p in (Path(settings.MEDIA_ROOT) / "store" / "quotes").rglob("*.*")] \
            if (Path(settings.MEDIA_ROOT) / "store" / "quotes").exists() else []
        self.assertEqual(left, [])

    def test_a_design_taken_off_sale_cannot_be_ordered(self):
        token = self.design_quote().data["token"]
        for change in ({"store_published": False}, {"active": False}):
            with self.subTest(change):
                Product.objects.filter(pk=self.design.pk).update(**change)
                res = self.order(quote=token)
                self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_unavailable"))
                Product.objects.filter(pk=self.design.pk).update(store_published=True, active=True)
        self.assertEqual(self.order(quote=token).status_code, 201)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                       STORE_PUBLIC_URL="https://store.example.com")
    def test_the_confirmation_names_the_design(self):
        from django.core import mail
        placed = self.order(quote=self.design_quote().data["token"]).data
        from apps.sales.payments import fake
        body = json.dumps(event("payment.captured", placed["razorpay_order_id"], amount=49900)).encode()
        with self.captureOnCommitCallbacks(execute=True):
            self.client.generic("POST", "/api/v1/hooks/razorpay/", body, content_type="application/json",
                                HTTP_X_RAZORPAY_EVENT_ID="evt_m", HTTP_X_RAZORPAY_SIGNATURE=fake.sign_webhook(body))
        self.assertIn("Starry night, 10 x 15 cm", mail.outbox[0].body)
        # a ready-made design printed to order says when it ships, by the design print days (#363)
        self.assertIn("Starry night, 10 x 15 cm (printed to order)", mail.outbox[0].body)
        self.assertIn("Your order ships together, within 7 days.", mail.outbox[0].body)
        self.assertNotIn("dispatch it in about", mail.outbox[0].body)
        self.assertIn("within 7 days", mail.outbox[0].alternatives[0][0])
