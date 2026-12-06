"""Product parts and remembered object names (docs/04 "Products and parts", docs/06)."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.catalog import services
from apps.catalog.models import PartAlias, ProductPart
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import make_product, make_user


def dino(actor):
    product = make_product("DINO-01", name="Dino")
    parts = {name: services.create_part(actor=actor, product_id=product.pk, name=name, qty_per_product=qty,
                                        weight_g=Decimal(weight))
             for name, qty, weight in (("Head", 1, "20"), ("Body", 1, "30"), ("Tail", 1, "8"), ("Leg", 4, "5"))}
    return product, parts


class PartServiceTests(TestCase):
    def setUp(self):
        self.actor = make_user("maker", "Production")
        self.product, self.parts = dino(self.actor)

    def test_dino_has_four_parts(self):
        rows = ProductPart.objects.filter(product=self.product).order_by("id")
        self.assertEqual([(p.name, p.qty_per_product, p.weight_g) for p in rows],
                         [("Head", 1, Decimal("20.00")), ("Body", 1, Decimal("30.00")),
                          ("Tail", 1, Decimal("8.00")), ("Leg", 4, Decimal("5.00"))])
        self.assertEqual(AuditLog.objects.filter(table_name="catalog_productpart", action="create").count(), 4)

    def test_duplicate_name_is_refused_in_any_case(self):
        with self.assertRaises(DomainError) as err:
            services.create_part(actor=self.actor, product_id=self.product.pk, name=" leg ", qty_per_product=2)
        self.assertEqual((err.exception.code, err.exception.status_code), ("duplicate_name", 400))
        # another product may use the same name
        other = make_product("CAT-01", name="Cat")
        services.create_part(actor=self.actor, product_id=other.pk, name="Leg", qty_per_product=4)

    def test_rename_and_deactivate_are_audited(self):
        leg = self.parts["Leg"]
        services.update_part(actor=self.actor, part_id=leg.pk, name="Front leg", weight_g=Decimal("5"))
        services.update_part(actor=self.actor, part_id=leg.pk, active=False)
        leg.refresh_from_db()
        self.assertEqual((leg.name, leg.active), ("Front leg", False))
        rows = AuditLog.objects.filter(table_name="catalog_productpart", action="update", row_id=str(leg.pk))
        # an unchanged weight is not written as a change
        self.assertEqual([r.after_json for r in rows.order_by("id")], [{"name": "Front leg"}, {"active": False}])

    def test_rename_onto_another_part_is_refused(self):
        with self.assertRaises(DomainError) as err:
            services.update_part(actor=self.actor, part_id=self.parts["Leg"].pk, name="TAIL")
        self.assertEqual(err.exception.code, "duplicate_name")

    def test_lithophane_cannot_have_parts(self):
        litho = make_product("LITHO-01", name="Lithophane", tracking_level="unit")
        with self.assertRaises(DomainError) as err:
            services.create_part(actor=self.actor, product_id=litho.pk, name="Frame", qty_per_product=1)
        self.assertEqual((err.exception.code, err.exception.status_code), ("parts_not_allowed", 400))

    def test_alias_belongs_to_one_part_of_a_product(self):
        alias = services.add_alias(actor=self.actor, part_id=self.parts["Leg"].pk, alias="DINO_leg_v2")
        self.assertEqual(alias.product_id, self.product.pk)
        # the same name again for the same part is a no-op
        self.assertEqual(services.add_alias(actor=self.actor, part_id=self.parts["Leg"].pk, alias="dino_LEG_v2"), alias)
        with self.assertRaises(DomainError) as err:
            services.add_alias(actor=self.actor, part_id=self.parts["Tail"].pk, alias="Dino_Leg_V2")
        self.assertEqual(err.exception.code, "duplicate_alias")
        services.remove_alias(actor=self.actor, alias_id=alias.pk)
        self.assertFalse(PartAlias.objects.exists())
        self.assertEqual(AuditLog.objects.filter(table_name="catalog_partalias").count(), 2)

    def test_database_keeps_aliases_unique_per_product(self):
        PartAlias.objects.create(part=self.parts["Leg"], product=self.product, alias="x")
        with self.assertRaises(IntegrityError), transaction.atomic():
            PartAlias.objects.create(part=self.parts["Tail"], product=self.product, alias="X")

    def test_database_checks_quantities(self):
        for bad in ({"qty_per_product": 0}, {"qty_per_product": 1, "weight_g": -1}):
            with self.subTest(bad), self.assertRaises(IntegrityError), transaction.atomic():
                ProductPart.objects.create(product=self.product, name="Bad", **bad)


class PartApiTests(APITestCase):
    def setUp(self):
        self.maker = make_user("maker", "Production")
        self.product = make_product("DINO-01", name="Dino")

    def test_production_manager_sets_up_dino(self):
        self.client.force_authenticate(self.maker)
        url = f"/api/v1/products/{self.product.pk}/parts/"
        for name, qty in (("Head", 1), ("Body", 1), ("Tail", 1), ("Leg", 4)):
            res = self.client.post(url, {"name": name, "qty_per_product": qty, "weight_g": "5.5"}, format="json")
            self.assertEqual(res.status_code, 201, res.data)
        rows = self.client.get(url).data
        self.assertEqual([(r["name"], r["qty_per_product"]) for r in rows],
                         [("Head", 1), ("Body", 1), ("Tail", 1), ("Leg", 4)])
        leg = rows[3]["id"]
        res = self.client.patch(f"/api/v1/parts/{leg}/", {"qty_per_product": 2, "product": 999}, format="json")
        self.assertEqual((res.status_code, res.data["qty_per_product"], res.data["product"]), (200, 2, self.product.pk))
        res = self.client.post(f"/api/v1/parts/{leg}/aliases/", {"alias": "DINO-01_Leg_left"}, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(self.client.get(f"/api/v1/parts/{leg}/").data["aliases"][0]["alias"], "DINO-01_Leg_left")
        self.assertEqual(self.client.delete(f"/api/v1/aliases/{res.data['id']}/").status_code, 204)
        self.assertEqual(self.client.get(f"/api/v1/parts/{leg}/aliases/").data, [])

    def test_errors_use_the_shared_shape(self):
        self.client.force_authenticate(self.maker)
        url = f"/api/v1/products/{self.product.pk}/parts/"
        self.client.post(url, {"name": "Leg", "qty_per_product": 4}, format="json")
        res = self.client.post(url, {"name": "LEG", "qty_per_product": 4}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "duplicate_name"))
        res = self.client.post(url, {"name": "Arm", "qty_per_product": 0}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))
        self.assertIn("qty_per_product", res.data["error"]["fields"])
        res = self.client.post(url, {"name": "   ", "qty_per_product": 1}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.get("/api/v1/products/999999/parts/").status_code, 404)

    def test_packing_cannot_see_or_change_parts(self):
        part = services.create_part(actor=self.maker, product_id=self.product.pk, name="Leg", qty_per_product=4)
        self.client.force_authenticate(make_user("packer", "Packing"))
        self.assertEqual(self.client.get(f"/api/v1/products/{self.product.pk}/parts/").status_code, 403)
        self.assertEqual(self.client.patch(f"/api/v1/parts/{part.pk}/", {"name": "x"}, format="json").status_code, 403)
        res = self.client.post(f"/api/v1/parts/{part.pk}/aliases/", {"alias": "x"}, format="json")
        self.assertEqual(res.status_code, 403)

    def test_production_manager_creates_products_and_it_is_audited(self):
        self.client.force_authenticate(self.maker)
        res = self.client.post("/api/v1/products/", {"sku": "CAT-01", "name": "Cat", "category": "toy"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.client.patch(f"/api/v1/products/{res.data['id']}/", {"base_price": "99.00", "name": "Cat"}, format="json")
        rows = AuditLog.objects.filter(table_name="catalog_product", row_id=str(res.data["id"])).order_by("id")
        self.assertEqual([r.action for r in rows], ["create", "update"])
        self.assertEqual((rows[1].before_json, rows[1].after_json), ({"base_price": "0.00"}, {"base_price": "99.00"}))
        self.assertEqual(rows[1].actor, self.maker)

    def test_a_product_with_parts_cannot_become_unit_tracked(self):
        services.create_part(actor=self.maker, product_id=self.product.pk, name="Leg", qty_per_product=4)
        self.client.force_authenticate(self.maker)
        res = self.client.patch(f"/api/v1/products/{self.product.pk}/", {"tracking_level": "unit"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "parts_not_allowed"))

    def test_no_alias_for_an_inactive_part(self):
        part = services.create_part(actor=self.maker, product_id=self.product.pk, name="Leg", qty_per_product=4,
                                    active=False)
        self.client.force_authenticate(self.maker)
        res = self.client.post(f"/api/v1/parts/{part.pk}/aliases/", {"alias": "x"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "part_inactive"))

    def test_parts_of_a_deleted_product_are_gone(self):
        from django.utils import timezone

        part = services.create_part(actor=self.maker, product_id=self.product.pk, name="Leg", qty_per_product=4)
        self.product.deleted_at = timezone.now()
        self.product.save()
        self.client.force_authenticate(self.maker)
        self.assertEqual(self.client.get(f"/api/v1/parts/{part.pk}/").status_code, 404)


class PartPermissionMigrationTests(TestCase):
    def test_migration_adds_the_parts_permissions_and_keeps_the_owners_edits(self):
        import importlib

        from django.apps import apps as django_apps
        from django.contrib.auth.models import Group, Permission

        migration = importlib.import_module("apps.catalog.migrations.0006_production_manager_parts")
        group = Group.objects.get(name="Production Manager")
        added = [Permission.objects.get(content_type__app_label=p.split(".")[0], codename=p.split(".")[1])
                 for p in migration.ADDED]
        extra = Permission.objects.get(codename="view_salesorder")
        group.permissions.remove(*added)
        group.permissions.add(extra)
        migration.forwards(django_apps, None)
        perms = set(group.permissions.all())
        self.assertTrue(set(added) <= perms)
        self.assertIn(extra, perms)
        self.assertTrue(AuditLog.objects.filter(table_name="auth_group", row_id=str(group.pk)).exists())
        migration.backwards(django_apps, None)
        perms = set(group.permissions.all())
        self.assertFalse(set(added) & perms)
        self.assertIn(extra, perms)
