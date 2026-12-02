"""Ready-made designs on products (docs/05 "product", docs/06 "POST /products/{id}/design-image/"; #182)."""
import json
import tempfile
from urllib.parse import urlsplit

from django.db import IntegrityError, transaction
from django.test import override_settings
from rest_framework.test import APITestCase

from apps.catalog.models import Product, ProductPart
from apps.core import storage
from apps.core.models import AuditLog
from apps.core.tests.factories import make_product, make_user


def make_design(sku="LITHO-STAR", **kw):
    return Product.objects.create(sku=sku, name="Starry night", category="lithophane", tracking_level="unit",
                                  is_design=True, **kw)


class DesignRuleTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(make_user())  # Owner

    def test_only_a_unit_tracked_lithophane_can_be_a_design(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.create(sku="DSK-1", name="Dino", category="decor", is_design=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.create(sku="LITHO-B", name="Batch litho", category="lithophane", tracking_level="batch",
                                   is_design=True)
        dino = make_product("DSK-2")
        res = self.client.patch(f"/api/v1/products/{dino.pk}/", {"is_design": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "design_not_lithophane"))
        res = self.client.post("/api/v1/products/", {"sku": "LITHO-NEW", "name": "New design", "category": "lithophane",
                                                     "tracking_level": "unit", "is_design": True}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertTrue(res.data["is_design"])

    def test_only_a_design_with_artwork_can_be_published(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.create(sku="LITHO-P", name="P", category="lithophane", tracking_level="unit",
                                   store_published=True)
        design = make_design()
        res = self.client.patch(f"/api/v1/products/{design.pk}/", {"store_published": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "publish_needs_image"))
        Product.objects.filter(pk=design.pk).update(design_image_key="catalog/designs/1/art.png")
        res = self.client.patch(f"/api/v1/products/{design.pk}/", {"is_design": False, "store_published": True},
                                format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "publish_needs_design"))
        from apps.catalog.models import DesignSlice, LithophaneSize
        size = LithophaneSize.objects.create(name="A5", width_mm=100, height_mm=150, product=Product.objects.create(
            sku="LITHO-SZ", name="Size product", category="lithophane", tracking_level="unit"))
        DesignSlice.objects.create(product=design, size=size, status="ready", grams=40, minutes=150,
                                   suggested_price=349)  # sliced (#183)
        res = self.client.patch(f"/api/v1/products/{design.pk}/",
                                {"store_published": True, "store_description": "A night sky, softly lit."},
                                format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["store_published"], res.data["store_description"]),
                         (True, "A night sky, softly lit."))

    def test_a_design_cannot_move_out_of_lithophane(self):
        design = make_design()
        res = self.client.patch(f"/api/v1/products/{design.pk}/", {"category": "decor"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "design_not_lithophane"))

    def test_a_product_with_parts_cannot_become_a_design(self):
        dino = make_product("DSK-9")
        ProductPart.objects.create(product=dino, name="Leg", qty_per_product=4)
        res = self.client.patch(f"/api/v1/products/{dino.pk}/", {"category": "lithophane", "tracking_level": "unit",
                                                                "is_design": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "parts_not_allowed"))

    def test_no_image_means_no_link(self):
        design, plain = make_design(), make_product("DSK-3")
        for product in (design, plain):
            self.assertIsNone(self.client.get(f"/api/v1/products/{product.pk}/").data["design_image_url"])


class DesignImageTests(APITestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        self.design = make_design()
        self.url = f"/api/v1/products/{self.design.pk}/design-image/"
        self.client.force_authenticate(make_user())

    def put(self, link, data, content_type):
        parts = urlsplit(link)
        return self.client.generic("PUT", f"{parts.path}?{parts.query}", data, content_type=content_type)

    def upload(self, data=b"art", content_type="image/png"):
        """Both steps: ask for a link, PUT the file, confirm."""
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(self.url, {"content_type": content_type}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.put(res.data["upload_url"], data, content_type).status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            done = self.client.post(f"{self.url}confirm/")
        self.assertEqual(done.status_code, 200, done.data)
        self.design.refresh_from_db()
        return done

    def test_upload_then_confirm_shows_the_image(self):
        done = self.upload(b"\x89PNG art")
        self.assertTrue(self.design.design_image_key.startswith(f"catalog/designs/{self.design.pk}/"))
        self.assertTrue(self.design.design_image_key.endswith(".png"))
        self.assertEqual(self.design.design_image_pending_key, "")
        self.assertEqual(storage.read_bytes(self.design.design_image_key), b"\x89PNG art")
        self.assertTrue(done.data["design_image_url"])
        entry = AuditLog.objects.filter(table_name="catalog_product", row_id=str(self.design.pk)).latest("id")
        self.assertEqual(entry.after_json["design_image_key"], self.design.design_image_key)
        self.assertEqual(entry.after_json["reason"], "added")

    def test_a_new_image_replaces_the_old_one_only_once_it_is_there(self):
        self.upload(b"old")
        old_key = self.design.design_image_key
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(self.url, {"content_type": "image/jpeg"}, format="json")  # the PUT never happens
        self.design.refresh_from_db()
        self.assertEqual(self.design.design_image_key, old_key)  # still shown
        self.assertTrue(storage.exists(old_key))
        res = self.client.post(f"{self.url}confirm/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "image_missing"))
        self.upload(b"new", "image/jpeg")
        self.assertNotEqual(self.design.design_image_key, old_key)
        self.assertTrue(self.design.design_image_key.endswith(".jpg"))
        self.assertFalse(storage.exists(old_key))
        self.assertEqual(storage.read_bytes(self.design.design_image_key), b"new")

    def test_confirm_needs_a_started_upload(self):
        res = self.client.post(f"{self.url}confirm/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "no_pending_image"))

    def test_a_product_that_stops_being_a_design_drops_its_artwork(self):
        self.upload()
        key = self.design.design_image_key
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.patch(f"/api/v1/products/{self.design.pk}/", {"is_design": False}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertIsNone(res.data["design_image_url"])
        self.design.refresh_from_db()
        self.assertEqual(self.design.design_image_key, "")
        self.assertFalse(storage.exists(key))

    def test_no_key_is_returned_as_a_field(self):
        """Keys appear only inside signed links, never as fields of their own."""
        self.upload()
        res = self.client.post(self.url, {"content_type": "image/webp"}, format="json")
        for body in (res.data, self.client.get(f"/api/v1/products/{self.design.pk}/").data,
                     self.client.get("/api/v1/products/").data):
            text = json.dumps(body, default=str)
            self.assertNotIn("design_image_key", text)
            self.assertNotIn("pending_key", text)

    def test_refusals(self):
        res = self.client.post(self.url, {"content_type": "image/gif"}, format="json")
        self.assertEqual(res.status_code, 400)
        other = Product.objects.create(sku="LITHO-PLAIN", name="Plain", category="lithophane", tracking_level="unit")
        res = self.client.post(f"/api/v1/products/{other.pk}/design-image/", {"content_type": "image/png"},
                               format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "not_a_design"))

    def test_roles_without_product_changes_are_refused(self):
        for role in ("Packing", "Support"):
            with self.subTest(role):
                self.client.force_authenticate(make_user(f"u-{role}", role=role))
                for url in (self.url, f"{self.url}confirm/"):
                    self.assertEqual(self.client.post(url, {"content_type": "image/png"}, format="json").status_code,
                                     403)
        self.design.refresh_from_db()
        self.assertEqual((self.design.design_image_key, self.design.design_image_pending_key), ("", ""))
