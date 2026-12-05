"""Components: bought parts and their cost per unit (docs/05 "component", docs/06 "/components/"; #317)."""
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APITestCase

from apps.catalog import services
from apps.catalog.models import Component
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import make_user

URL = "/api/v1/components/"


class ComponentServiceTests(TestCase):
    def setUp(self):
        self.owner = make_user()

    def test_create_tidies_and_audits(self):
        row = services.create_component(actor=self.owner, name="  LED   strip ", unit="m", unit_cost=Decimal("40"),
                                        notes=" 5 V  warm white ")
        self.assertEqual((row.name, row.unit, row.unit_cost, row.notes, row.active),
                         ("LED strip", "m", Decimal("40"), "5 V warm white", True))
        log = AuditLog.objects.get(table_name="catalog_component", action="create")
        self.assertEqual((log.row_id, log.after_json["unit_cost"]), (str(row.pk), "40.00"))

    def test_a_cost_change_is_audited_with_its_old_value(self):
        row = services.create_component(actor=self.owner, name="USB-C port", unit_cost=Decimal("12"))
        services.update_component(actor=self.owner, component_id=row.pk, unit_cost=Decimal("14.50"))
        log = AuditLog.objects.get(table_name="catalog_component", action="update")
        self.assertEqual((log.before_json, log.after_json), ({"unit_cost": "12.00"}, {"unit_cost": "14.50"}))
        # nothing changed: nothing written
        services.update_component(actor=self.owner, component_id=row.pk, unit_cost=Decimal("14.5"))
        self.assertEqual(AuditLog.objects.filter(table_name="catalog_component", action="update").count(), 1)

    def test_rules(self):
        services.create_component(actor=self.owner, name="Switch", unit_cost=Decimal("5"))
        cases = (({"name": "switch"}, "duplicate_name", "name"), ({"name": "  "}, "validation_error", "name"),
                 ({"name": "Wire", "unit_cost": Decimal("-1")}, "validation_error", "unit_cost"),
                 ({"name": "Wire", "unit": "kg"}, "validation_error", "unit"))
        for over, code, field in cases:
            with self.subTest(over):
                values = {"name": "Switch", "unit_cost": Decimal("5"), **over}
                with self.assertRaises(DomainError) as ctx:
                    services.create_component(actor=self.owner, **values)
                self.assertEqual((ctx.exception.code, list(ctx.exception.fields)), (code, [field]))
        self.assertEqual(Component.objects.count(), 1)


class ComponentApiTests(APITestCase):
    def setUp(self):
        self.led = services.create_component(actor=None, name="LED strip", unit="m", unit_cost=Decimal("40"))
        self.old = services.create_component(actor=None, name="Battery holder", unit_cost=Decimal("9"), active=False)

    def test_owner_lists_creates_and_changes(self):
        self.client.force_authenticate(make_user())
        res = self.client.get(URL)
        self.assertEqual([r["name"] for r in res.data["results"]], ["Battery holder", "LED strip"])
        self.assertEqual(res.data["results"][1]["unit_cost"], "40.00")
        active = self.client.get(URL, {"active": "true"}).data["results"]
        self.assertEqual([r["name"] for r in active], ["LED strip"])
        res = self.client.post(URL, {"name": "Switch", "unit": "pc", "unit_cost": "5"}, format="json")
        self.assertEqual((res.status_code, res.data["unit_cost"]), (201, "5.00"))
        res = self.client.patch(f"{URL}{self.led.pk}/", {"unit_cost": "42.5", "active": False}, format="json")
        self.assertEqual((res.status_code, res.data["unit_cost"], res.data["active"]), (200, "42.50", False))
        res = self.client.post(URL, {"name": "led STRIP", "unit_cost": "1"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "duplicate_name"))
        res = self.client.post(URL, {"name": "Wire", "unit_cost": "-3"}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["unit_cost"]))
        self.assertEqual(self.client.delete(f"{URL}{self.led.pk}/").status_code, 405)

    def test_roles(self):
        self.client.force_authenticate(make_user("pm", role="Production Manager"))
        res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("unit_cost", res.data["results"][0])  # costs need core.view_costs
        self.assertEqual(self.client.post(URL, {"name": "Wire", "unit_cost": "3"}, format="json").status_code, 403)
        self.assertEqual(self.client.patch(f"{URL}{self.led.pk}/", {"unit_cost": "1"}, format="json").status_code,
                         403)
        self.client.force_authenticate(make_user("packer", role="Packing"))
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)


class ComponentModelCleanTests(TestCase):
    def test_django_admin_tidies_and_refuses_a_duplicate(self):
        from django.core.exceptions import ValidationError

        services.create_component(actor=None, name="LED strip", unit_cost=Decimal("40"))
        row = Component(name=" led   STRIP ", unit_cost=Decimal("1"))
        with self.assertRaises(ValidationError):
            row.full_clean()
        row = Component(name=" USB-C   port ", unit_cost=Decimal("12"))
        row.full_clean()
        self.assertEqual(row.name, "USB-C port")
