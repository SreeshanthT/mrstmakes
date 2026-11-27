from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from rest_framework.test import APITestCase

from apps.catalog.models import Printer
from apps.core.tests.factories import make_printer, make_user

COSTS = ("purchase_cost", "resale_value", "parts_budget", "life_hours")


class PrinterCostApiTests(APITestCase):
    def setUp(self):
        for name, role in (("owner", "Owner"), ("maker", "Production"), ("packer", "Packing"), ("helper", "Support")):
            make_user(name, role)
        self.printer = make_printer(purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                                    resale_value=Decimal("6000"))

    def login(self, username):
        res = self.client.post("/api/v1/auth/login/", {"username": username, "password": "pw12345"}, format="json")
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {res.data['token']}")

    def test_owner_sees_cost_fields(self):
        self.login("owner")
        row = self.client.get("/api/v1/printers/").data["results"][0]
        self.assertEqual((row["purchase_cost"], row["life_hours"]), ("30000.00", 5000))

    def test_production_manager_does_not_see_cost_fields(self):
        for username in ("maker",):
            self.login(username)
            row = self.client.get("/api/v1/printers/").data["results"][0]
            self.assertEqual(row["code"], "A1-01")
            self.assertFalse(set(COSTS) & set(row), username)
            detail = self.client.get(f"/api/v1/printers/{self.printer.pk}/").data
            self.assertFalse(set(COSTS) & set(detail), username)

    def test_packing_and_support_cannot_read_printers(self):
        for username in ("packer", "helper"):  # no screen of theirs uses printers
            self.login(username)
            self.assertEqual(self.client.get("/api/v1/printers/").status_code, 403, username)

    def test_zero_life_hours_is_refused(self):
        self.login("owner")
        res = self.client.post("/api/v1/printers/", {"code": "A1-02", "name": "A1", "life_hours": 0}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.data["error"]["code"], "validation_error")
        self.assertIn("life_hours", res.data["error"]["fields"])

    def test_resale_above_cost_is_refused(self):
        self.login("owner")
        res = self.client.patch(f"/api/v1/printers/{self.printer.pk}/", {"resale_value": "36000.01"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("resale_value", res.data["error"]["fields"])
        res = self.client.patch(f"/api/v1/printers/{self.printer.pk}/", {"resale_value": "36000"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        res = self.client.post("/api/v1/printers/", {"code": "A1-03", "name": "A1", "resale_value": "1"}, format="json")
        self.assertEqual(res.status_code, 400)  # defaults are 0 for the price and parts budget

    def test_lowering_the_price_below_resale_is_refused(self):
        self.login("owner")
        url = f"/api/v1/printers/{self.printer.pk}/"
        # partial PATCHes are checked against the stored figures (6,000 parts, 6,000 resale)
        self.assertEqual(self.client.patch(url, {"purchase_cost": "0"}, format="json").status_code, 200)  # 6,000 = 6,000
        res = self.client.patch(url, {"parts_budget": "5999"}, format="json")  # 5,999 < 6,000 resale
        self.assertEqual(res.status_code, 400)
        self.assertIn("resale_value", res.data["error"]["fields"])

    def test_only_owner_can_edit_costs(self):
        self.login("maker")
        res = self.client.patch(f"/api/v1/printers/{self.printer.pk}/", {"purchase_cost": "1"}, format="json")
        self.assertEqual(res.status_code, 403)


class PrinterCostModelTests(APITestCase):
    def test_clean_reports_resale_rule(self):
        printer = Printer(code="A1-09", name="A1", resale_value=Decimal("10"))
        with self.assertRaises(ValidationError) as ctx:
            printer.full_clean()
        self.assertIn("resale_value", ctx.exception.message_dict)

    def test_database_enforces_the_rules(self):
        for bad in ({"life_hours": 0}, {"resale_value": Decimal("10")}, {"purchase_cost": Decimal("-1")},
                    {"parts_budget": Decimal("-1"), "purchase_cost": Decimal("5")}):
            with self.subTest(bad), transaction.atomic(), self.assertRaises(IntegrityError):
                Printer.objects.create(code="A1-10", name="A1", **bad)
