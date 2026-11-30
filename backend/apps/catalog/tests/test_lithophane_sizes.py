"""Lithophane sizes the store offers (docs/05 "lithophane_size", docs/06; #158)."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.catalog import services
from apps.catalog.models import LithophaneSize, Product
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import make_product, make_user


def product(sku, category="lithophane", tracking_level="unit"):
    return Product.objects.create(sku=sku, name=sku, category=category, tracking_level=tracking_level)


def litho_product(sku="LITHO-A5"):
    return product(sku)


def size_values(product, **over):
    values = {"name": "15 x 20 cm", "width_mm": Decimal("150"), "height_mm": Decimal("200"), "product": product,
              "addon_name": "Wooden stand", "addon_price": Decimal("150.00"), "sort_order": 2}
    values.update(over)
    return values


class SizeServiceTests(TestCase):
    def setUp(self):
        self.owner = make_user()
        self.product = litho_product()

    def test_create_derives_orientation_and_writes_an_audit_row(self):
        size = services.create_size(actor=self.owner, **size_values(self.product, name="  15 x 20   cm "))
        self.assertEqual((size.name, size.orientation, size.min_thickness_mm, size.max_thickness_mm, size.border_mm),
                         ("15 x 20 cm", "portrait", Decimal("0.80"), Decimal("3.00"), Decimal("3.0")))
        row = AuditLog.objects.get(table_name="catalog_lithophanesize", action="create")
        self.assertEqual((row.row_id, row.after_json["product"]), (str(size.pk), self.product.pk))
        for w, h, expected in ((200, 150, "landscape"), (100, 100, "square")):
            s = services.create_size(actor=self.owner, **size_values(self.product, name=f"{w}x{h}",
                                                                      width_mm=Decimal(w), height_mm=Decimal(h)))
            self.assertEqual(s.orientation, expected)

    def test_update_records_only_what_changed(self):
        size = services.create_size(actor=self.owner, **size_values(self.product))
        size = services.update_size(actor=self.owner, size_id=size.pk, width_mm=Decimal("250"), active=False)
        self.assertEqual((size.orientation, size.active), ("landscape", False))
        row = AuditLog.objects.get(table_name="catalog_lithophanesize", action="update")
        self.assertEqual(row.before_json, {"width_mm": "150.0", "active": True, "orientation": "portrait"})
        self.assertEqual(row.after_json, {"width_mm": "250.0", "active": False, "orientation": "landscape"})
        services.update_size(actor=self.owner, size_id=size.pk, sort_order=2)  # no change, no row
        self.assertEqual(AuditLog.objects.filter(table_name="catalog_lithophanesize", action="update").count(), 1)

    def test_rules_give_400_naming_the_field(self):
        cases = [
            ({"min_thickness_mm": Decimal("3"), "max_thickness_mm": Decimal("3")}, "max_thickness_mm"),
            ({"min_thickness_mm": Decimal("0")}, "min_thickness_mm"),
            ({"width_mm": Decimal("0")}, "width_mm"),
            ({"height_mm": Decimal("300")}, "height_mm"),
            ({"border_mm": Decimal("75")}, "border_mm"),  # 2 x 75 = the width: no picture left
            ({"border_mm": Decimal("-1")}, "border_mm"),
            ({"addon_price": Decimal("-5")}, "addon_price"),
        ]
        for over, field in cases:
            with self.subTest(over), self.assertRaises(DomainError) as ctx:
                services.create_size(actor=self.owner, **size_values(self.product, **over))
            self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("validation_error", 400))
            self.assertIn(field, ctx.exception.fields)
        self.assertFalse(LithophaneSize.objects.exists())

    def test_only_a_unit_tracked_lithophane_product(self):
        for wrong in (make_product("DINO-01"), product("LITHO-B", tracking_level="batch"),
                      product("CUBE-U", category="decor")):
            with self.subTest(wrong.sku), self.assertRaises(DomainError) as ctx:
                services.create_size(actor=self.owner, **size_values(wrong))
            self.assertEqual((ctx.exception.status_code, list(ctx.exception.fields)), (400, ["product"]))
        size = LithophaneSize(**size_values(make_product("DINO-02")))
        with self.assertRaises(ValidationError):
            size.clean()  # Django admin uses the same rule

    def test_duplicate_name_in_any_case(self):
        services.create_size(actor=self.owner, **size_values(self.product))
        with self.assertRaises(DomainError) as ctx:
            services.create_size(actor=self.owner, **size_values(self.product, name="15 X 20 CM"))
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("duplicate_name", 400))


class SizeApiTests(APITestCase):
    def setUp(self):
        self.product = litho_product()
        self.size = services.create_size(actor=None, **size_values(self.product))

    def test_owner_creates_lists_and_changes(self):
        self.client.force_authenticate(make_user())
        res = self.client.post("/api/v1/lithophane-sizes/", {
            "name": "10 x 15 cm", "width_mm": "100", "height_mm": "150", "product": self.product.pk,
        }, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["orientation"], res.data["product_sku"], res.data["min_thickness_mm"]),
                         ("portrait", "LITHO-A5", "0.80"))
        res = self.client.patch(f"/api/v1/lithophane-sizes/{self.size.pk}/", {"active": False}, format="json")
        self.assertEqual((res.status_code, res.data["active"]), (200, False))
        names = [r["name"] for r in self.client.get("/api/v1/lithophane-sizes/").data["results"]]
        self.assertEqual(names, ["10 x 15 cm", "15 x 20 cm"])  # sort_order 0 before 2

    def test_rule_violations_are_400_in_the_shared_shape(self):
        self.client.force_authenticate(make_user())
        res = self.client.post("/api/v1/lithophane-sizes/", {
            "name": "Bad", "width_mm": "100", "height_mm": "150", "product": self.product.pk,
            "min_thickness_mm": "3", "max_thickness_mm": "1",
        }, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertIn("max_thickness_mm", res.data["error"]["fields"])
        res = self.client.post("/api/v1/lithophane-sizes/", {
            "name": "Dino size", "width_mm": "100", "height_mm": "150", "product": make_product("DINO-01").pk,
        }, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["product"]))

    def test_permission_matrix(self):
        url, item = "/api/v1/lithophane-sizes/", f"/api/v1/lithophane-sizes/{self.size.pk}/"
        body = {"name": "New", "width_mm": "100", "height_mm": "100", "product": self.product.pk}
        expected = {
            "Owner": (200, 200, 201, 200, 405),
            "Production": (200, 200, 403, 403, 403),
            "Support": (403, 403, 403, 403, 403),
            "Packing": (403, 403, 403, 403, 403),
        }
        for n, (role, codes) in enumerate(expected.items()):
            with self.subTest(role):
                self.client.force_authenticate(make_user(f"user{n}", role))
                got = (self.client.get(url).status_code, self.client.get(item).status_code,
                       self.client.post(url, {**body, "name": f"New {n}"}, format="json").status_code,
                       self.client.patch(item, {"sort_order": n}, format="json").status_code,
                       self.client.delete(item).status_code)
                self.assertEqual(got, codes)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(url).status_code, 401)
        self.assertTrue(LithophaneSize.objects.filter(pk=self.size.pk).exists())


class SizeSelfReviewTests(APITestCase):
    def setUp(self):
        self.owner = make_user()
        self.product = litho_product()
        self.size = services.create_size(actor=self.owner, **size_values(self.product))

    def test_a_product_with_sizes_keeps_category_and_tracking(self):
        self.client.force_authenticate(self.owner)
        for change in ({"tracking_level": "batch"}, {"category": "decor"}):
            with self.subTest(change):
                res = self.client.patch(f"/api/v1/products/{self.product.pk}/", change, format="json")
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "product_has_sizes"))
        res = self.client.patch(f"/api/v1/products/{self.product.pk}/", {"name": "Lithophane A5",
                                                                        "category": "lithophane"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)  # unchanged category and other edits are fine

    def test_a_size_whose_product_changed_can_still_be_deactivated(self):
        Product.objects.filter(pk=self.product.pk).update(tracking_level="batch")  # e.g. changed in Django admin
        size = services.update_size(actor=self.owner, size_id=self.size.pk, active=False)
        self.assertFalse(size.active)
        with self.assertRaises(DomainError):  # choosing such a product is still refused
            services.update_size(actor=self.owner, size_id=self.size.pk, product=make_product("DINO-09"))

    def test_audit_formats_an_untouched_addon_price(self):
        size = services.create_size(actor=self.owner, name="8 x 8 cm", width_mm=Decimal("80"),
                                    height_mm=Decimal("80"), product=self.product)
        row = AuditLog.objects.get(table_name="catalog_lithophanesize", action="create", row_id=str(size.pk))
        self.assertEqual((row.after_json["addon_price"], row.after_json["border_mm"]), ("0.00", "3.0"))

    def test_a_name_taken_at_the_same_moment_is_a_400(self):
        from unittest import mock

        with mock.patch.object(services, "_check_size"):  # both requests passed the check before either saved
            with self.assertRaises(DomainError) as ctx:
                services.create_size(actor=self.owner, **size_values(self.product, name="15 X 20 CM"))
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("duplicate_name", 400))

    def test_admin_tidies_names_and_checks_them_in_any_case(self):
        size = LithophaneSize(**size_values(self.product, name="  15  x 20 CM ", addon_name=" Oak   stand "))
        with self.assertRaises(ValidationError) as ctx:
            size.clean()
        self.assertIn("name", ctx.exception.message_dict)
        size = LithophaneSize(**size_values(self.product, name="  10  x 15 cm ", addon_name=" Oak   stand "))
        size.clean()
        self.assertEqual((size.name, size.addon_name), ("10 x 15 cm", "Oak stand"))
