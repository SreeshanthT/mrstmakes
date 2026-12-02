"""Ready-made designs sliced and priced per size (docs/06 "POST /products/{id}/slice-design/"; #183)."""
import tempfile
from decimal import Decimal
from unittest import mock

from django.test import override_settings
from rest_framework.test import APITestCase

from apps.catalog import services as catalog
from apps.catalog.models import DesignSlice, Product
from apps.core import storage
from apps.core.models import Setting
from apps.core.tests.factories import make_printer, make_user
from apps.production.slicer import SliceFailed, SliceResult
from apps.store.services import SAMPLE_PHOTO

URL = "/api/v1/products/{}/"


def sliced(grams=40.0, minutes=150):
    return SliceResult(minutes=minutes, grams=grams, layers=200, gcode_3mf=b"3mf bytes")


class DesignSliceFixture(APITestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        override = override_settings(MEDIA_ROOT=tmp.name, AWS_STORAGE_BUCKET="")
        override.enable()
        self.addCleanup(override.disable)
        printer = make_printer("A1-09", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                               resale_value=Decimal("6000"), life_hours=5000)
        Setting.objects.update_or_create(key="store_pricing_printer", defaults={"value": str(printer.pk)})
        litho = Product.objects.create(sku="LITHO-A", name="Lithophane", category="lithophane", tracking_level="unit")
        self.small = catalog.create_size(actor=None, name="10 x 15 cm", width_mm=Decimal("100"),
                                         height_mm=Decimal("150"), product=litho, sort_order=1)
        self.large = catalog.create_size(actor=None, name="15 x 20 cm", width_mm=Decimal("150"),
                                         height_mm=Decimal("200"), product=litho, sort_order=2)
        self.retired = catalog.create_size(actor=None, name="Old", width_mm=Decimal("90"), height_mm=Decimal("90"),
                                           product=litho, active=False)
        self.design = Product.objects.create(sku="LITHO-STAR", name="Starry night", category="lithophane",
                                             tracking_level="unit", is_design=True,
                                             design_image_key="catalog/designs/1/art.jpg")
        storage.put_bytes(self.design.design_image_key, SAMPLE_PHOTO.read_bytes(), "image/jpeg")
        self.client.force_authenticate(make_user())  # Owner: sees costs

    def slice_all(self, result=None, **patch):
        with mock.patch("apps.production.slicer.slice_stl", return_value=result or sliced(), **patch) as slicer, \
                self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(URL.format(self.design.pk) + "slice-design/")
        return res, slicer


class SliceTests(DesignSliceFixture):
    def test_one_slice_per_active_size_with_its_price_and_file(self):
        res, slicer = self.slice_all()
        self.assertEqual(res.status_code, 202, res.data)
        self.assertEqual(slicer.call_count, 2)  # the retired size is left out
        rows = {r.size_id: r for r in DesignSlice.objects.all()}
        self.assertEqual(set(rows), {self.small.pk, self.large.pk})
        for row in rows.values():
            self.assertEqual((row.status, row.grams, row.minutes), ("ready", Decimal("40.00"), 150))
            self.assertGreater(row.suggested_price, 0)
            self.assertEqual(storage.read_bytes(row.sliced_3mf_key), b"3mf bytes")
            self.assertEqual(row.params["thickness"]["max_mm"], "3.00")
        listed = self.client.get(URL.format(self.design.pk) + "design-slices/").data
        self.assertEqual([r["size"]["name"] for r in listed], ["10 x 15 cm", "15 x 20 cm"])
        self.assertEqual(listed[0]["price"], listed[0]["suggested_price"])
        self.assertTrue(listed[0]["sliced_3mf_url"])
        self.assertEqual((listed[0]["grams"], listed[0]["minutes"]), ("40.00", 150))
        self.assertNotIn("sliced_3mf_key", listed[0])

    def test_slicing_again_keeps_the_override(self):
        self.slice_all()
        row = DesignSlice.objects.get(size=self.small)
        res = self.client.patch(URL.format(self.design.pk) + "design-slices/",
                                {"slice": row.pk, "price_override": "499.00"}, format="json")
        self.assertEqual((res.status_code, res.data["price"]), (200, "499.00"))
        self.slice_all(sliced(grams=60.0, minutes=200))
        row.refresh_from_db()
        self.assertEqual((row.price_override, row.grams, row.status), (Decimal("499.00"), Decimal("60.00"), "ready"))
        res = self.client.patch(URL.format(self.design.pk) + "design-slices/",
                                {"slice": row.pk, "price_override": None}, format="json")
        self.assertEqual(res.data["price"], res.data["suggested_price"])

    def test_a_size_that_cannot_slice_keeps_the_reason(self):
        self.slice_all(side_effect=SliceFailed("Model too thin for the nozzle"))
        self.assertEqual(set(DesignSlice.objects.values_list("status", flat=True)), {"failed"})
        self.assertIn("too thin", DesignSlice.objects.first().failure_reason)

    def test_refusals(self):
        plain = Product.objects.create(sku="LITHO-P", name="P", category="lithophane", tracking_level="unit")
        res = self.client.post(URL.format(plain.pk) + "slice-design/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "not_a_design"))
        Product.objects.filter(pk=self.design.pk).update(design_image_key="")
        res = self.client.post(URL.format(self.design.pk) + "slice-design/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_image_missing"))

    def test_bad_prices_are_refused(self):
        self.slice_all()
        row = DesignSlice.objects.first()
        for bad in ("0", "-5", "abc"):
            with self.subTest(bad):
                res = self.client.patch(URL.format(self.design.pk) + "design-slices/",
                                        {"slice": row.pk, "price_override": bad}, format="json")
                self.assertEqual(res.status_code, 400)
        other = Product.objects.create(sku="LITHO-O", name="O", category="lithophane", tracking_level="unit",
                                       is_design=True)
        res = self.client.patch(URL.format(other.pk) + "design-slices/", {"slice": row.pk, "price_override": "10"},
                                format="json")
        self.assertEqual(res.status_code, 404)  # a slice of another design

    def test_costs_only_for_those_who_may_see_them(self):
        self.slice_all()
        self.client.force_authenticate(make_user("support", role="Support"))
        row = self.client.get(URL.format(self.design.pk) + "design-slices/").data[0]
        self.assertNotIn("grams", row)
        self.assertNotIn("minutes", row)
        self.assertIn("price", row)


class PublishTests(DesignSliceFixture):
    def test_a_design_needs_a_ready_slice_before_it_is_published(self):
        res = self.client.patch(URL.format(self.design.pk), {"store_published": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_not_sliced"))
        self.slice_all()
        res = self.client.patch(URL.format(self.design.pk), {"store_published": True}, format="json")
        self.assertEqual((res.status_code, res.data["store_published"]), (200, True))

    def test_a_slice_of_a_retired_size_does_not_count(self):
        self.slice_all()
        catalog.update_size(actor=None, size_id=self.small.pk, active=False)
        catalog.update_size(actor=None, size_id=self.large.pk, active=False)
        res = self.client.patch(URL.format(self.design.pk), {"store_published": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "design_not_sliced"))


class PermissionTests(DesignSliceFixture):
    def test_roles_without_product_changes_are_refused(self):
        self.slice_all()
        row = DesignSlice.objects.first()
        for role in ("Packing", "Support"):
            with self.subTest(role):
                self.client.force_authenticate(make_user(f"u-{role}", role=role))
                self.assertEqual(self.client.post(URL.format(self.design.pk) + "slice-design/").status_code, 403)
                res = self.client.patch(URL.format(self.design.pk) + "design-slices/",
                                        {"slice": row.pk, "price_override": "1"}, format="json")
                self.assertEqual(res.status_code, 403)
        row.refresh_from_db()
        self.assertIsNone(row.price_override)
