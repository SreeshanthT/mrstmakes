"""Bills of materials on lithophane sizes and honeycomb frames (docs/05 "bom_line", docs/06; #318)."""
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from rest_framework.test import APITestCase

from apps.catalog import bom, services
from apps.catalog.models import BomLine, Product
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import make_user
from apps.honeycomb.models import FrameSize


def litho_size(name="15 x 20 cm"):
    product = Product.objects.get_or_create(sku="LITHO-A5", defaults={"name": "Lithophane", "category": "lithophane",
                                                                       "tracking_level": "unit"})[0]
    return services.create_size(actor=None, name=name, width_mm=Decimal("150"), height_mm=Decimal("200"),
                                product=product)


def add_kit(owner, cost, name="Light kit"):
    """A bought part on a size's or frame's bill of materials (#320)."""
    from apps.catalog import bom, services as catalog

    part = catalog.create_component(actor=None, name=name, unit_cost=Decimal(cost))
    bom.add_line(actor=None, owner=owner, component_id=part.pk, qty=1)
    return part


class BomServiceTests(TestCase):
    def setUp(self):
        self.owner = make_user()
        self.size = litho_size()
        self.frame = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        self.led = services.create_component(actor=None, name="LED strip", unit="m", unit_cost=Decimal("40"))
        self.usb = services.create_component(actor=None, name="USB-C port", unit_cost=Decimal("12.35"))

    def test_lines_and_their_cost(self):
        bom.add_line(actor=self.owner, owner=self.size, component_id=self.led.pk, qty=Decimal("0.6"))
        bom.add_line(actor=self.owner, owner=self.size, component_id=self.usb.pk, qty=2)
        self.assertEqual([(l.component.name, l.sort_order) for l in bom.lines(self.size)],
                         [("LED strip", 1), ("USB-C port", 2)])
        self.assertEqual(bom.components_cost(self.size), Decimal("48.70"))  # 24.00 + 24.70
        # the frame's list is its own
        self.assertEqual(bom.components_cost(self.frame), Decimal("0.00"))
        bom.add_line(actor=self.owner, owner=self.frame, component_id=self.led.pk, qty=1)
        self.assertEqual(bom.components_cost(self.frame), Decimal("40.00"))
        log = AuditLog.objects.filter(table_name="catalog_bomline", action="create").first()
        self.assertEqual((log.after_json["owner"], log.after_json["qty"]), ("lithophane_size", "0.600"))

    def test_change_and_remove_are_audited(self):
        line = bom.add_line(actor=self.owner, owner=self.size, component_id=self.led.pk, qty=1)
        bom.update_line(actor=self.owner, owner=self.size, line_id=line.pk, qty=Decimal("1.5"))
        log = AuditLog.objects.get(table_name="catalog_bomline", action="update")
        self.assertEqual((log.before_json, log.after_json), ({"qty": "1.000"}, {"qty": "1.500"}))
        bom.remove_line(actor=self.owner, owner=self.size, line_id=line.pk)
        self.assertFalse(BomLine.objects.exists())
        self.assertEqual(AuditLog.objects.get(table_name="catalog_bomline", action="delete").before_json["component"],
                         self.led.pk)

    def test_rules(self):
        bom.add_line(actor=self.owner, owner=self.size, component_id=self.led.pk, qty=1)
        with self.assertRaises(DomainError) as ctx:
            bom.add_line(actor=self.owner, owner=self.size, component_id=self.led.pk, qty=1)
        self.assertEqual(ctx.exception.code, "duplicate_component")
        services.update_component(actor=None, component_id=self.usb.pk, active=False)
        for component, qty, field in ((self.usb.pk, 1, "component"), (999, 1, "component"),
                                      (self.led.pk, 0, "qty"), (self.led.pk, "0.0001", "qty")):
            with self.subTest((component, qty)):
                with self.assertRaises(DomainError) as ctx:
                    bom.add_line(actor=self.owner, owner=self.frame, component_id=component, qty=qty)
                self.assertEqual(list(ctx.exception.fields), [field])
        # a line from another size is not found through this one
        other = litho_size("10 x 15 cm")
        line = bom.lines(self.size).first()
        from rest_framework.exceptions import NotFound
        with self.assertRaises(NotFound):
            bom.remove_line(actor=self.owner, owner=other, line_id=line.pk)

    def test_database_constraints(self):
        for values in ({}, {"lithophane_size": self.size, "frame_size": self.frame},
                       {"lithophane_size": self.size, "qty": Decimal(0)}):
            with self.subTest(values), self.assertRaises(IntegrityError), transaction.atomic():
                BomLine.objects.create(**{"component": self.led, "qty": Decimal(1), **values})

    def test_a_component_in_use_cannot_be_deleted(self):
        from django.db.models import ProtectedError

        bom.add_line(actor=self.owner, owner=self.size, component_id=self.led.pk, qty=1)
        with self.assertRaises(ProtectedError):
            self.led.delete()


class BomApiTests(APITestCase):
    def setUp(self):
        self.size = litho_size()
        self.frame = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        self.led = services.create_component(actor=None, name="LED strip", unit="m", unit_cost=Decimal("40"))
        self.urls = (f"/api/v1/lithophane-sizes/{self.size.pk}/bom/", f"/api/v1/honeycomb/frame-sizes/{self.frame.pk}/bom/")

    def test_owner_edits_both_kinds_of_list(self):
        self.client.force_authenticate(make_user())
        for url in self.urls:
            with self.subTest(url):
                res = self.client.post(url, {"component": self.led.pk, "qty": "0.5"}, format="json")
                self.assertEqual(res.status_code, 201, res.data)
                line = res.data["lines"][0]
                self.assertEqual((line["component_name"], line["unit"], line["qty"], line["line_cost"]),
                                 ("LED strip", "m", "0.500", "20.00"))
                self.assertEqual(res.data["components_cost"], "20.00")
                res = self.client.patch(f"{url}{line['id']}/", {"qty": "1.25"}, format="json")
                self.assertEqual((res.status_code, res.data["components_cost"]), (200, "50.00"))
                res = self.client.post(url, {"component": self.led.pk, "qty": "1"}, format="json")
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "duplicate_component"))
                res = self.client.delete(f"{url}{line['id']}/")
                self.assertEqual((res.status_code, res.data["lines"]), (200, []))
                self.assertEqual(self.client.delete(f"{url}{line['id']}/").status_code, 404)
        res = self.client.get(f"/api/v1/lithophane-sizes/{self.size.pk}/")
        self.assertEqual(res.data["components_cost"], "0.00")

    def test_a_huge_sort_order_is_a_400(self):
        self.client.force_authenticate(make_user())
        res = self.client.post(self.urls[0], {"component": self.led.pk, "qty": "1", "sort_order": 3000000000},
                               format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["sort_order"]))

    def test_addon_price_is_gone(self):
        self.client.force_authenticate(make_user())
        res = self.client.patch(f"/api/v1/lithophane-sizes/{self.size.pk}/", {"addon_price": "99"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("addon_price", res.data)

    def test_roles(self):
        bom.add_line(actor=None, owner=self.frame, component_id=self.led.pk, qty=1)
        self.client.force_authenticate(make_user("pm", role="Production Manager"))
        # Production views both lists without costs, and edits the frame list (it changes frame sizes)
        for url in self.urls:
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            self.assertNotIn("components_cost", res.data)
        self.assertNotIn("line_cost", self.client.get(self.urls[1]).data["lines"][0])
        self.assertEqual(self.client.post(self.urls[0], {"component": self.led.pk, "qty": "1"}, format="json")
                         .status_code, 403)
        self.assertEqual(self.client.patch(f"{self.urls[1]}{bom.lines(self.frame).first().pk}/", {"qty": "2"},
                                           format="json").status_code, 200)
        self.client.force_authenticate(make_user("support", role="Support"))
        self.assertEqual(self.client.get(self.urls[0]).status_code, 403)


class AddonMigrationTests(TransactionTestCase):
    """catalog/0018: an add-on price becomes a component and a line x 1."""

    available_apps = list(settings.INSTALLED_APPS)
    BEFORE = [("catalog", "0017_bom")]
    AFTER = [("catalog", "0018_addon_to_bom")]

    def tearDown(self):
        MigrationExecutor(connection).migrate(MigrationExecutor(connection).loader.graph.leaf_nodes())

    def test_addons_become_lines(self):
        executor = MigrationExecutor(connection)
        executor.migrate(self.BEFORE)
        apps = executor.loader.project_state(self.BEFORE).apps
        Product = apps.get_model("catalog", "Product")
        Size = apps.get_model("catalog", "LithophaneSize")
        Frame = apps.get_model("honeycomb", "FrameSize")
        product = Product.objects.create(sku="LITHO-X", name="L", category="lithophane", tracking_level="unit")
        sizes = {}
        for name, addon, price in (("A", "Wooden stand", "150"), ("B", "wooden  stand", "150"),
                                   ("C", "Wooden stand", "180"), ("D", "", "25"), ("E", "Box", "0")):
            sizes[name] = Size.objects.create(name=name, width_mm=100, height_mm=150, orientation="portrait",
                                              addon_name=addon, addon_price=Decimal(price), product=product)
        hc = Product.objects.create(sku="HC-X", name="H", category="honeycomb", tracking_level="unit")
        Frame.objects.create(name="Test frame", shape="rect", art_width_mm=120, art_height_mm=150, product=hc,
                             addon_name="Wall hook", addon_price=Decimal("20"))
        # an inactive component of the same name is not reused
        Component = apps.get_model("catalog", "Component")
        Component.objects.create(name="Box", unit="pc", unit_cost=Decimal("0"), active=False)
        Size.objects.create(name="F", width_mm=100, height_mm=150, orientation="portrait", addon_name="Box",
                            addon_price=Decimal("30"), product=product)

        executor = MigrationExecutor(connection)
        executor.migrate(self.AFTER)
        apps = executor.loader.project_state(self.AFTER).apps
        Line = apps.get_model("catalog", "BomLine")
        got = {(l.lithophane_size.name if l.lithophane_size_id else "frame"): (l.component.name, l.component.unit_cost,
                                                                                 l.qty)
               for l in Line.objects.select_related("component", "lithophane_size")}
        self.assertEqual(got, {
            "A": ("Wooden stand", Decimal("150.00"), Decimal("1.000")),
            "B": ("Wooden stand", Decimal("150.00"), Decimal("1.000")),  # same name, same price: one component
            "C": ("Wooden stand (C)", Decimal("180.00"), Decimal("1.000")),
            "D": ("Add-on", Decimal("25.00"), Decimal("1.000")),
            "F": ("Box (F)", Decimal("30.00"), Decimal("1.000")),
            "frame": ("Wall hook", Decimal("20.00"), Decimal("1.000")),
        })
        # back: the lines go, the components stay; forward again reuses them
        executor = MigrationExecutor(connection)
        executor.migrate(self.BEFORE)
        apps = executor.loader.project_state(self.BEFORE).apps
        self.assertFalse(apps.get_model("catalog", "BomLine").objects.exists())
        count = apps.get_model("catalog", "Component").objects.count()
        executor = MigrationExecutor(connection)
        executor.migrate(self.AFTER)
        apps = executor.loader.project_state(self.AFTER).apps
        self.assertEqual(apps.get_model("catalog", "BomLine").objects.count(), 6)
        self.assertEqual(apps.get_model("catalog", "Component").objects.count(), count)
