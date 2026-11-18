from rest_framework.test import APITestCase

from apps.core.models import AuditLog
from apps.core.tests.factories import make_user
from apps.sales.models import Channel, Customer


class ApiTestCase(APITestCase):
    def setUp(self):
        self.users = {role: make_user(role.lower(), role) for role in ("Owner", "Production", "Packing", "Support")}

    def login(self, role):
        self.client.force_authenticate(self.users[role])


class SeedChannelsTests(APITestCase):
    def test_migration_creates_phase_1_channels(self):
        kinds = dict(Channel.objects.values_list("code", "kind"))
        self.assertEqual(kinds, {"amazon": "marketplace", "flipkart": "marketplace", "whatsapp": "whatsapp"})
        self.assertFalse(Channel.objects.exclude(commission_pct=0).exists())


class ChannelApiTests(ApiTestCase):
    def test_owner_creates_and_edits_channel(self):
        self.login("Owner")
        res = self.client.post("/api/v1/channels/", {"code": "store", "kind": "store"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        res = self.client.patch(f"/api/v1/channels/{res.data['id']}/", {"commission_pct": "12.50"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data["commission_pct"], "12.50")
        log = AuditLog.objects.filter(table_name="sales_channel", action="update").get()
        self.assertEqual(log.before_json, {"commission_pct": "0.00"})
        self.assertEqual(log.after_json, {"commission_pct": "12.50"})
        self.assertEqual(log.actor, self.users["Owner"])

    def test_create_audit_records_saved_defaults(self):
        self.login("Owner")
        self.client.post("/api/v1/channels/", {"code": "store", "kind": "store"}, format="json")
        after = AuditLog.objects.get(table_name="sales_channel", action="create").after_json
        self.assertEqual(after["commission_pct"], "0.00")
        self.assertIs(after["active"], True)

    def test_commission_must_be_0_to_100(self):
        self.login("Owner")
        amazon = Channel.objects.get(code="amazon")
        for bad in ("-1", "100.01", "150"):
            res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"commission_pct": bad}, format="json")
            self.assertEqual(res.status_code, 400, bad)
            self.assertEqual(res.data["error"]["code"], "validation_error")
            self.assertIn("commission_pct", res.data["error"]["fields"])
        res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"commission_pct": "100"}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_code_and_kind_fixed_after_create(self):
        self.login("Owner")
        amazon = Channel.objects.get(code="amazon")
        res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"code": "amzn", "kind": "store"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(set(res.data["error"]["fields"]), {"code", "kind"})
        amazon.refresh_from_db()
        self.assertEqual((amazon.code, amazon.kind), ("amazon", "marketplace"))
        # sending the same values is harmless
        res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"code": "amazon", "active": False}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_other_roles_refused(self):
        amazon = Channel.objects.get(code="amazon")
        for role in ("Production", "Packing", "Support"):
            self.login(role)
            self.assertEqual(self.client.get("/api/v1/channels/").status_code, 403, role)
            self.assertEqual(
                self.client.post("/api/v1/channels/", {"code": "x", "kind": "store"}, format="json").status_code,
                403, role,
            )
            res = self.client.patch(f"/api/v1/channels/{amazon.pk}/", {"active": False}, format="json")
            self.assertEqual(res.status_code, 403, role)
            self.assertEqual(res.data["error"]["code"], "permission_denied")

    def test_delete_not_allowed(self):
        self.login("Owner")
        amazon = Channel.objects.get(code="amazon")
        self.assertEqual(self.client.delete(f"/api/v1/channels/{amazon.pk}/").status_code, 405)

    def test_anonymous_refused(self):
        self.assertEqual(self.client.get("/api/v1/channels/").status_code, 401)


class CustomerApiTests(ApiTestCase):
    def test_owner_and_support_manage_customers(self):
        for i, role in enumerate(("Owner", "Support")):
            self.login(role)
            res = self.client.post(
                "/api/v1/customers/",
                {"name": f"Anu {i}", "phone": f"+91 9000000{i}", "email": f"anu{i}@example.com"},
                format="json",
            )
            self.assertEqual(res.status_code, 201, res.data)
            cid = res.data["id"]
            self.assertEqual(self.client.get(f"/api/v1/customers/{cid}/").status_code, 200)
            res = self.client.patch(f"/api/v1/customers/{cid}/", {"active": False}, format="json")
            self.assertEqual(res.status_code, 200)
            self.assertFalse(res.data["active"])
            self.assertEqual(self.client.get("/api/v1/customers/").data["count"], i + 1)
        self.assertEqual(AuditLog.objects.filter(table_name="sales_customer", action="create").count(), 2)
        self.assertEqual(AuditLog.objects.filter(table_name="sales_customer", action="update").count(), 2)

    def test_search_on_name_phone_email(self):
        Customer.objects.create(name="Anu Thomas", phone="+919446000111", email="anu@example.com")
        Customer.objects.create(name="Biju K", phone="+919847000222", email="biju@mail.in")
        self.login("Support")
        for term, expected in (("thomas", "Anu Thomas"), ("9847", "Biju K"), ("mail.in", "Biju K")):
            res = self.client.get("/api/v1/customers/", {"search": term})
            self.assertEqual([c["name"] for c in res.data["results"]], [expected], term)

    def test_production_and_packing_refused(self):
        customer = Customer.objects.create(name="Anu")
        for role in ("Production", "Packing"):
            self.login(role)
            self.assertEqual(self.client.get("/api/v1/customers/").status_code, 403, role)
            self.assertEqual(self.client.post("/api/v1/customers/", {"name": "x"}, format="json").status_code, 403)
            self.assertEqual(
                self.client.patch(f"/api/v1/customers/{customer.pk}/", {"name": "y"}, format="json").status_code, 403
            )

    def test_delete_not_allowed(self):
        customer = Customer.objects.create(name="Anu")
        self.login("Owner")
        self.assertEqual(self.client.delete(f"/api/v1/customers/{customer.pk}/").status_code, 405)
        self.assertTrue(Customer.objects.filter(pk=customer.pk).exists())
