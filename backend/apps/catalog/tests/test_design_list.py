"""The admin's Ready-made designs page: creating a design by name, the list, and the home-page pick (#297)."""
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase

from apps.catalog import services
from apps.catalog.models import DesignSlice, LithophaneSize, Product
from apps.core.models import AuditLog
from apps.core.tests.factories import make_user

URL = "/api/v1/products/designs/"


def size(name, active=True):
    holder = Product.objects.create(sku=f"LITHO-{name}", name=f"{name} product", category="lithophane",
                                    tracking_level="unit")
    return LithophaneSize.objects.create(name=name, width_mm=100, height_mm=150, product=holder, active=active)


class CreateDesignTests(APITestCase):
    def setUp(self):
        self.owner = make_user()

    def test_a_design_is_a_unit_tracked_lithophane_with_the_next_free_sku(self):
        first = services.create_design(actor=self.owner, name="  Starry   night ", store_description="A sky.")
        self.assertEqual((first.sku, first.name, first.category, first.tracking_level, first.is_design),
                         ("DSN-0001", "Starry night", "lithophane", "unit", True))
        self.assertEqual(first.store_description, "A sky.")
        Product.objects.create(sku="DSN-0007", name="Old", category="lithophane", tracking_level="unit")
        Product.objects.create(sku="DSN-OLD", name="Odd SKU", category="decor")  # not a number: ignored
        self.assertEqual(services.create_design(actor=self.owner, name="Moon").sku, "DSN-0008")
        self.assertTrue(AuditLog.objects.filter(table_name="catalog_product", row_id=first.pk, action="create").exists())

    def test_post_creates_and_answers_the_product(self):
        self.client.force_authenticate(self.owner)
        res = self.client.post(URL, {"name": "Elephant", "store_description": "Soft glow."}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["sku"], res.data["is_design"], res.data["store_featured"]), ("DSN-0001", True, False))
        res = self.client.post(URL, {"name": "   "}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_only_staff_who_add_products_may_create(self):
        self.client.force_authenticate(make_user("viewer", perms=["catalog.view_product"]))
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(self.client.post(URL, {"name": "X"}, format="json").status_code, 403)
        self.client.force_authenticate(make_user("nobody", perms=[]))
        self.assertEqual(self.client.get(URL).status_code, 403)


class DesignListTests(APITestCase):
    def setUp(self):
        self.owner = make_user()
        self.client.force_authenticate(self.owner)

    def test_rows_in_store_order_with_ready_sizes_and_the_lowest_price(self):
        a5, a4, old = size("A5"), size("A4"), size("Old", active=False)
        moon = services.create_design(actor=self.owner, name="Moon")
        star = services.create_design(actor=self.owner, name="Star")
        Product.objects.filter(pk=moon.pk).update(store_sort=2)
        Product.objects.filter(pk=star.pk).update(store_sort=1)
        services.create_design(actor=self.owner, name="Aardvark")  # no position (0): after the numbered ones
        DesignSlice.objects.create(product=moon, size=a5, status="ready", grams=40, minutes=100, suggested_price=349)
        DesignSlice.objects.create(product=moon, size=a4, status="ready", grams=60, minutes=150, suggested_price=499,
                                   price_override=299)
        DesignSlice.objects.create(product=moon, size=old, status="ready", grams=10, minutes=10, suggested_price=99)
        DesignSlice.objects.create(product=star, size=a5, status="failed")
        services.create_design(actor=self.owner, name="Gone")
        Product.objects.filter(name="Gone").update(deleted_at="2026-01-01T00:00:00Z")
        Product.objects.create(sku="PLAIN", name="Not a design", category="decor")

        res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        rows = res.data["results"]
        self.assertEqual([r["name"] for r in rows], ["Star", "Moon", "Aardvark"])
        self.assertEqual((rows[0]["ready_sizes"], rows[0]["from_price"]), (0, None))
        self.assertEqual((rows[1]["ready_sizes"], rows[1]["from_price"]), (2, "299.00"))
        self.assertNotIn("design_image_key", rows[1])


class HomePagePickTests(APITestCase):
    def setUp(self):
        self.client.force_authenticate(make_user())
        self.design = services.create_design(actor=make_user("maker"), name="Moon")

    def test_the_database_keeps_featured_designs_on_sale(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Product.objects.filter(pk=self.design.pk).update(store_featured=True)

    def test_featuring_needs_the_design_on_sale_and_taking_it_off_sale_unfeatures_it(self):
        url = f"/api/v1/products/{self.design.pk}/"
        res = self.client.patch(url, {"store_featured": True}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "feature_needs_publish"))
        Product.objects.filter(pk=self.design.pk).update(store_published=True, design_image_key="catalog/designs/a.png")
        res = self.client.patch(url, {"store_featured": True, "store_sort": 3}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["store_featured"], res.data["store_sort"]), (True, 3))
        res = self.client.patch(url, {"store_published": False}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["store_published"], res.data["store_featured"]), (False, False))
