"""Roles are groups holding Django permissions (docs/03). The matrix pins who may call what."""
import importlib
from io import StringIO

from django.apps import apps as django_apps
from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.models import AuditLog
from apps.core.roles import DEFAULT_ROLES, PRODUCTION, ROLES, sync_roles

from .factories import make_user

MISSING = 999999  # a row that does not exist: allowed -> 404 (or 400), refused -> 403

# (method, path) -> roles that may call it. Owner is always allowed (every permission).
MATRIX = {
    ("get", "/products/"): {"Production", "Packing", "Support"},
    ("post", "/products/"): {"Production"},
    ("patch", f"/products/{MISSING}/"): {"Production"},
    ("get", f"/products/{MISSING}/parts/"): {"Production"},
    ("post", f"/products/{MISSING}/parts/"): {"Production"},
    ("get", f"/parts/{MISSING}/"): {"Production"},
    ("patch", f"/parts/{MISSING}/"): {"Production"},
    ("get", f"/parts/{MISSING}/aliases/"): {"Production"},
    ("post", f"/parts/{MISSING}/aliases/"): {"Production"},
    ("delete", f"/aliases/{MISSING}/"): {"Production"},
    ("get", "/printers/"): {"Production"},
    ("post", "/printers/"): set(),
    ("patch", f"/printers/{MISSING}/"): set(),
    ("get", "/spools/"): {"Production"},
    ("post", "/spools/"): {"Production"},
    ("patch", f"/spools/{MISSING}/"): {"Production"},
    ("get", "/batches/"): {"Production"},
    ("post", "/batches/"): {"Production"},
    ("post", f"/batches/{MISSING}/start/"): {"Production"},
    ("post", f"/batches/{MISSING}/assign-printer/"): {"Production"},
    ("post", f"/printers/{MISSING}/unassign/"): {"Production"},
    ("post", f"/batches/{MISSING}/runs/"): {"Production"},
    ("get", "/runs/"): {"Production"},
    ("get", f"/runs/{MISSING}/"): {"Production"},
    ("post", f"/runs/{MISSING}/finish/"): {"Production"},
    ("post", f"/runs/{MISSING}/cancel/"): {"Production"},
    ("post", f"/runs/{MISSING}/resolve/"): {"Production"},
    ("post", f"/runs/{MISSING}/qc/"): {"Production"},
    ("post", f"/batches/{MISSING}/finish/"): {"Production"},
    ("post", f"/batches/{MISSING}/cancel/"): {"Production"},
    ("post", f"/batches/{MISSING}/qc/"): {"Production"},
    ("get", f"/batches/{MISSING}/cost/"): set(),
    ("get", f"/batches/{MISSING}/summary/"): {"Production"},
    ("post", f"/batches/{MISSING}/close/"): {"Production"},
    ("get", "/stock/"): {"Production", "Packing", "Support"},
    ("get", "/lots/"): {"Production", "Packing", "Support"},
    ("get", f"/lots/{MISSING}/movements/"): {"Production", "Packing", "Support"},
    ("post", f"/lots/{MISSING}/adjust/"): set(),
    ("get", "/part-stock/"): {"Production"},
    ("post", f"/part-stock/{MISSING}/scrap/"): set(),
    ("post", f"/part-stock/{MISSING}/adjust/"): set(),
    ("get", "/orders/"): {"Packing", "Support"},
    ("get", f"/orders/{MISSING}/"): {"Packing", "Support"},
    ("post", f"/orders/{MISSING}/confirm/"): {"Support"},
    ("post", f"/orders/{MISSING}/cancel/"): {"Support"},
    ("post", f"/orders/{MISSING}/ship/"): {"Packing"},
    ("get", "/customers/"): {"Support"},
    ("post", "/customers/"): {"Support"},
    ("get", "/channels/"): set(),
    ("get", "/listings/"): set(),
    ("get", "/listings/price-suggestion/"): set(),
    ("get", "/shipments/"): {"Packing", "Support"},
    ("get", f"/shipments/{MISSING}/"): {"Packing", "Support"},
    ("post", f"/shipments/{MISSING}/return/"): {"Packing", "Support"},
    ("post", f"/shipments/{MISSING}/restock/"): {"Packing"},
    ("get", "/lithophane/"): {"Production", "Support"},
    ("post", f"/lithophane/{MISSING}/photo/"): {"Support"},
    ("post", f"/lithophane/{MISSING}/preview/"): {"Support"},
    ("post", f"/lithophane/{MISSING}/approve/"): {"Support"},
    ("post", f"/lithophane/{MISSING}/reject/"): {"Production"},
    ("get", "/settings/"): set(),
    ("patch", "/settings/"): set(),
    ("get", "/audit/"): set(),
    ("get", "/reports/waste/"): set(),
    ("get", "/dashboard/"): {"Production", "Packing", "Support"},
    ("get", "/me/"): {"Production", "Packing", "Support"},
}


class RoleMatrixTests(APITestCase):
    def setUp(self):
        self.users = {r: make_user(r.lower(), r) for r in ("Owner", "Production", "Packing", "Support")}
        self.superuser = User.objects.create_superuser("boss", password="pw12345")

    def call(self, user, method, path):
        self.client.force_authenticate(user)
        return getattr(self.client, method)(f"/api/v1{path}", {}, format="json")

    def test_every_role_gets_exactly_its_endpoints(self):
        for (method, path), allowed in MATRIX.items():
            for role, user in self.users.items():
                with self.subTest(role=role, call=f"{method.upper()} {path}"):
                    status = self.call(user, method, path).status_code
                    if role == "Owner" or role in allowed:
                        self.assertNotIn(status, (401, 403))
                    else:
                        self.assertEqual(status, 403)

    def test_superuser_without_groups_may_call_everything(self):
        for method, path in MATRIX:
            with self.subTest(call=f"{method.upper()} {path}"):
                self.assertNotIn(self.call(self.superuser, method, path).status_code, (401, 403))

    def test_inactive_user_is_refused(self):
        user = self.users["Owner"]
        user.is_active = False
        user.save()
        self.assertIn(self.call(user, "get", "/batches/").status_code, (401, 403))


class CustomRoleTests(APITestCase):
    def test_a_new_role_works_without_code(self):
        viewer = make_user("viewer", perms=["production.view_printbatch"])
        self.client.force_authenticate(viewer)
        self.assertEqual(self.client.get("/api/v1/batches/").status_code, 200)
        self.assertEqual(self.client.post("/api/v1/batches/", {}, format="json").status_code, 403)
        self.assertEqual(self.client.post(f"/api/v1/batches/{MISSING}/start/").status_code, 403)
        self.assertEqual(self.client.get("/api/v1/orders/").status_code, 403)

    def test_view_costs_shows_cost_fields_whatever_the_role(self):
        from .factories import make_printer

        printer = make_printer(purchase_cost=30000)
        maker = make_user("maker", "Production")
        self.client.force_authenticate(maker)
        self.assertNotIn("purchase_cost", self.client.get(f"/api/v1/printers/{printer.pk}/").data)
        self.assertEqual(self.client.get(f"/api/v1/batches/{MISSING}/cost/").status_code, 403)
        Group.objects.get(name=PRODUCTION).permissions.add(Permission.objects.get(codename="view_costs"))
        maker = User.objects.get(pk=maker.pk)  # permissions are cached on the user object
        self.client.force_authenticate(maker)
        self.assertEqual(self.client.get(f"/api/v1/printers/{printer.pk}/").data["purchase_cost"], "30000.00")
        self.assertEqual(self.client.get(f"/api/v1/batches/{MISSING}/cost/").status_code, 404)
        self.assertIn("stock_value", self.client.get("/api/v1/dashboard/").data)

    def test_user_without_any_permission_has_no_dashboard(self):
        self.client.force_authenticate(User.objects.create_user("nobody", password="pw12345"))
        res = self.client.get("/api/v1/dashboard/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (403, "no_role"))


class MeAndLoginTests(APITestCase):
    def test_me_and_login_return_role_and_permissions(self):
        make_user("maker", "Production")
        res = self.client.post("/api/v1/auth/login/", {"username": "maker", "password": "pw12345"}, format="json")
        self.assertEqual(res.data["role"], "Production Manager")
        self.assertEqual(res.data["permissions"], sorted(DEFAULT_ROLES[PRODUCTION]))
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {res.data['token']}")
        me = self.client.get("/api/v1/me/").data
        self.assertEqual((me["role"], me["permissions"]), ("Production Manager", sorted(DEFAULT_ROLES[PRODUCTION])))

    def test_superuser_is_owner_with_every_permission(self):
        self.client.force_authenticate(User.objects.create_superuser("boss", password="pw12345"))
        me = self.client.get("/api/v1/me/").data
        self.assertEqual(me["role"], "Owner")
        self.assertIn("core.view_costs", me["permissions"])
        self.assertEqual(len(me["permissions"]), Permission.objects.count())


class RoleSetupTests(TestCase):
    def test_migration_gives_every_default_role_its_set(self):
        for name in ROLES:
            group = Group.objects.get(name=name)
            perms = {f"{p.content_type.app_label}.{p.codename}" for p in group.permissions.all()}
            expected = DEFAULT_ROLES[name]
            if expected == "__all__":
                self.assertEqual(len(perms), Permission.objects.count(), name)
            else:
                self.assertEqual(perms, set(expected), name)

    def test_migration_renames_production_and_keeps_members(self):
        Group.objects.filter(name=PRODUCTION).delete()
        old = Group.objects.create(name="Production")
        member = User.objects.create_user("maker", password="pw12345")
        member.groups.add(old)
        migration = importlib.import_module("apps.core.migrations.0004_default_roles")
        migration.forwards(django_apps, None)
        group = Group.objects.get(pk=old.pk)
        self.assertEqual(group.name, PRODUCTION)
        self.assertTrue(group.user_set.filter(pk=member.pk).exists())
        self.assertTrue(User.objects.get(pk=member.pk).has_perm("production.run_printbatch"))
        self.assertFalse(Group.objects.filter(name="Production").exists())

    def test_create_roles_keeps_edits_unless_reset(self):
        group = Group.objects.get(name=PRODUCTION)
        group.permissions.add(Permission.objects.get(codename="view_salesorder"))
        call_command("create_roles", stdout=StringIO())
        self.assertTrue(group.permissions.filter(codename="view_salesorder").exists())
        out = StringIO()
        call_command("create_roles", "--reset", stdout=out)
        self.assertFalse(group.permissions.filter(codename="view_salesorder").exists())
        self.assertIn("reset: Production Manager", out.getvalue())

    def test_owner_group_is_always_topped_up(self):
        owner = Group.objects.get(name="Owner")
        owner.permissions.remove(Permission.objects.get(codename="view_costs"))
        self.assertEqual(sync_roles()["Owner"], "kept")
        self.assertTrue(owner.permissions.filter(codename="view_costs").exists())


class RoleAuditTests(TestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", password="pw12345")
        self.client.force_login(self.boss)

    def test_changing_a_role_in_admin_is_audited(self):
        group = Group.objects.get(name=PRODUCTION)
        perm = Permission.objects.get(codename="view_salesorder")
        ids = list(group.permissions.values_list("pk", flat=True)) + [perm.pk]
        AuditLog.objects.all().delete()  # the migrations' own rows
        res = self.client.post(f"/admin/auth/group/{group.pk}/change/", {"name": PRODUCTION, "permissions": ids})
        self.assertEqual(res.status_code, 302)
        row = AuditLog.objects.get(table_name="auth_group", row_id=str(group.pk))
        self.assertEqual(row.actor, self.boss)
        self.assertEqual(row.after_json["added"], ["sales.view_salesorder"])

    def test_giving_a_user_a_role_in_admin_is_audited(self):
        user = User.objects.create_user("maker", password="pw12345")
        group = Group.objects.get(name=PRODUCTION)
        res = self.client.post(f"/admin/auth/user/{user.pk}/change/", {
            "username": "maker", "is_active": "on", "groups": [group.pk],
            "date_joined_0": "2026-01-01", "date_joined_1": "10:00:00", "initial-date_joined_0": "2026-01-01",
            "initial-date_joined_1": "10:00:00",
        })
        self.assertEqual(res.status_code, 302, getattr(res, "context", None) and res.context["adminform"].form.errors)
        row = AuditLog.objects.get(table_name="auth_user", row_id=str(user.pk))
        self.assertEqual(row.after_json["groups"], [PRODUCTION])


class ReviewFollowUpTests(APITestCase):
    def test_spool_cost_is_read_only_with_view_costs(self):
        from .factories import make_spool

        spool = make_spool()
        self.client.force_authenticate(make_user("maker", "Production"))
        self.assertNotIn("cost_per_kg", self.client.get(f"/api/v1/spools/{spool.pk}/").data)
        res = self.client.post("/api/v1/spools/", {"material": "PLA", "colour": "red", "grams_initial": "1000",
                                                   "cost_per_kg": "950"}, format="json")
        self.assertEqual(res.status_code, 201, res.data)  # still entered when a spool is added
        self.assertNotIn("cost_per_kg", res.data)
        self.client.force_authenticate(make_user("owner"))
        self.assertEqual(self.client.get(f"/api/v1/spools/{spool.pk}/").data["cost_per_kg"], "900.00")

    def test_django_admin_is_for_superusers_only(self):
        staff = make_user("second-owner", "Owner")
        staff.is_staff = True
        staff.save()
        self.client.force_login(staff)
        self.assertEqual(self.client.get("/admin/").status_code, 302)  # sent to the admin login
        self.client.force_login(User.objects.create_superuser("boss", password="pw12345"))
        self.assertEqual(self.client.get("/admin/").status_code, 200)

    def test_migration_backwards_restores_the_old_name(self):
        migration = importlib.import_module("apps.core.migrations.0004_default_roles")
        migration.backwards(django_apps, None)
        self.assertTrue(Group.objects.filter(name="Production").exists())
        self.assertFalse(Group.objects.filter(name=PRODUCTION).exists())

    def test_create_roles_reset_is_audited(self):
        group = Group.objects.get(name=PRODUCTION)
        group.permissions.add(Permission.objects.get(codename="view_salesorder"))
        AuditLog.objects.all().delete()  # the migrations' own rows
        call_command("create_roles", "--reset", stdout=StringIO())
        row = AuditLog.objects.get(table_name="auth_group", row_id=str(group.pk))
        self.assertEqual(row.after_json["via"], "create_roles --reset")
        call_command("create_roles", "--reset", stdout=StringIO())  # nothing changed: no second row
        self.assertEqual(AuditLog.objects.filter(table_name="auth_group", row_id=str(group.pk)).count(), 1)
