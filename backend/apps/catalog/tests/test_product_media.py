"""A product's photos, print file and print configuration (#335)."""
import tempfile
from decimal import Decimal
from urllib.parse import urlsplit

from django.test import override_settings
from rest_framework.test import APITestCase

from apps.catalog.models import Product, ProductImage
from apps.catalog.tests.test_bom_printed import price_setup, sliced
from apps.core import storage
from apps.core.models import AuditLog
from apps.core.tests.factories import make_user
from apps.production.models import SlicerProfile
from apps.sales.models import Channel

URL = "/api/v1/products/"


class ProductMediaTests(APITestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        self.product = Product.objects.create(sku="STAND-M", name="Desk stand", category="accessory")
        self.url = f"{URL}{self.product.pk}/"
        self.client.force_authenticate(make_user())

    def put(self, link, data, content_type):
        parts = urlsplit(link)
        return self.client.generic("PUT", f"{parts.path}?{parts.query}", data, content_type=content_type)

    def add_photo(self, data=b"\x89PNG photo", alt=""):
        res = self.client.post(f"{self.url}images/", {"content_type": "image/png", "alt": alt}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.put(res.data["upload_url"], data, "image/png").status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            done = self.client.post(f"{self.url}images/{res.data['id']}/confirm/")
        self.assertEqual(done.status_code, 200, done.data)
        return done

    def upload(self, kind, data, content_type):
        res = self.client.post(f"{self.url}{kind}/", {"content_type": content_type}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.put(res.data["upload_url"], data, content_type).status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(f"{self.url}{kind}/confirm/")

    def test_photos_are_added_ordered_and_removed_with_links_never_keys(self):
        first = self.add_photo(alt="Front  view")
        second = self.add_photo()
        images = second.data["images"]
        self.assertEqual([i["alt"] for i in images], ["Front view", ""])
        self.assertTrue(all(i["url"] for i in images))
        self.assertNotIn("key", images[0])
        # move the second first, then remove the first photo
        res = self.client.patch(f"{self.url}images/{images[1]['id']}/", {"sort_order": 0}, format="json")
        self.assertEqual([i["id"] for i in res.data["images"]], [images[1]["id"], images[0]["id"]])
        key = ProductImage.objects.get(pk=images[0]["id"]).key
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.delete(f"{self.url}images/{images[0]['id']}/")
        self.assertEqual([i["id"] for i in res.data["images"]], [images[1]["id"]])
        self.assertFalse(storage.exists(key))
        self.assertTrue(AuditLog.objects.filter(table_name="catalog_productimage", action="delete").exists())
        # the product itself is never deleted
        self.assertEqual(self.client.delete(self.url).status_code, 405)
        self.assertIn("images", first.data)

    def test_refused_photo_uploads(self):
        res = self.client.post(f"{self.url}images/", {"content_type": "image/gif"}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["content_type"]))
        res = self.client.post(f"{self.url}images/", {"content_type": "image/png"}, format="json")
        res = self.client.post(f"{self.url}images/{res.data['id']}/confirm/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "file_missing"))
        # a link asked for and never used is dropped when the next photo starts, and never shown
        self.add_photo()
        self.assertEqual(ProductImage.objects.filter(product=self.product).count(), 1)

    def test_a_sliced_file_gives_the_grams_and_minutes_of_one_unit(self):
        res = self.client.patch(self.url, {"units_per_plate": 4, "filament_material": "PLA Matte",
                                           "filament_colour": "Black"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        # two plates: 120 + 60 min, 50 + 30 g, four stands on a plate
        done = self.upload("sliced", sliced((7200, [50]), (3600, [30])), "model/3mf")
        self.assertEqual(done.status_code, 200, done.data)
        self.assertEqual((done.data["weight_g"], done.data["print_minutes"]), ("20.00", 45))
        self.assertTrue(done.data["sliced_3mf_url"])
        self.assertNotIn("sliced_3mf_key", done.data)
        huge = self.upload("sliced", sliced((7200, [10_000_000])), "model/3mf")  # no real plate weighs that
        self.assertEqual((huge.status_code, huge.data["error"]["code"]), (400, "no_estimate"))
        bad = self.upload("sliced", b"PK not sliced", "model/3mf")
        self.assertEqual((bad.status_code, bad.data["error"]["code"]), (400, "no_estimate"))
        self.product.refresh_from_db()
        self.assertEqual((self.product.weight_g, self.product.print_minutes), (Decimal("20.00"), 45))
        # a new number of units on a plate divides the same plate again: 80 g, 180 min over 2
        res = self.client.patch(self.url, {"units_per_plate": 2}, format="json")
        self.assertEqual((res.data["weight_g"], res.data["print_minutes"]), ("40.00", 90))
        self.client.patch(self.url, {"units_per_plate": 4}, format="json")
        # the figures come from a file, not from a typed PATCH
        self.client.patch(self.url, {"weight_g": "1", "print_minutes": 1}, format="json")
        self.product.refresh_from_db()
        self.assertEqual(self.product.print_minutes, 45)

    def test_the_stl_replaces_the_old_one(self):
        first = self.upload("stl", b"solid a", "model/stl")
        self.assertEqual(first.status_code, 200, first.data)
        old = Product.objects.get(pk=self.product.pk).stl_key
        self.upload("stl", b"solid b", "application/octet-stream")
        self.assertFalse(storage.exists(old))
        self.assertNotIn("stl_key", self.client.get(self.url).data)

    def test_specs_and_profiles_are_checked(self):
        res = self.client.patch(self.url, {"specs": [{"label": " Size ", "value": "130 x 60 mm"},
                                                     {"label": "", "value": ""}]}, format="json")
        self.assertEqual((res.status_code, res.data["specs"]), (200, [{"label": "Size", "value": "130 x 60 mm"}]))
        res = self.client.patch(self.url, {"specs": [{"label": "Size", "value": ""}]}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["specs"]))
        process = SlicerProfile.objects.filter(kind="process").first()
        res = self.client.patch(self.url, {"filament_profile": process.pk}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["filament_profile"]))
        self.assertEqual(self.client.patch(self.url, {"process_profile": process.pk}, format="json").status_code,
                         200)
        res = self.client.patch(self.url, {"units_per_plate": 0}, format="json")
        self.assertEqual(res.status_code, 400)
        # a profile made inactive later does not block an edit that sends it again unchanged
        SlicerProfile.objects.filter(pk=process.pk).update(active=False)
        res = self.client.patch(self.url, {"process_profile": process.pk, "filament_colour": "Red"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)

    def test_the_estimated_price_is_for_costs_only(self):
        price_setup()
        Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE,
                                                                   "commission_pct": Decimal("2")})
        Product.objects.filter(pk=self.product.pk).update(weight_g=Decimal("50"), print_minutes=120)
        self.assertIsNotNone(self.client.get(self.url).data["estimated_price"])
        self.client.force_authenticate(make_user("pm", role="Production Manager"))
        res = self.client.get(self.url)
        self.assertIsNone(res.data["estimated_price"])
        # Packing looks at products but changes nothing
        self.client.force_authenticate(make_user("packer", role="Packing"))
        self.assertEqual(self.client.post(f"{self.url}images/", {"content_type": "image/png"},
                                          format="json").status_code, 403)

    def test_a_batch_shows_how_its_product_is_printed(self):
        from apps.production.services import plan_batch

        Product.objects.filter(pk=self.product.pk).update(filament_colour="Black", units_per_plate=4)
        batch = plan_batch(actor=None, product=Product.objects.get(pk=self.product.pk), qty_planned=8)
        config = self.client.get(f"/api/v1/batches/{batch.pk}/").data["print_config"]
        self.assertEqual((config["filament_colour"], config["units_per_plate"], config["sliced_3mf_url"]),
                         ("Black", 4, None))
