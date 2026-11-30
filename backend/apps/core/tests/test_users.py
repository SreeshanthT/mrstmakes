"""Staff logins managed from the panel: /users/ and /roles/ (docs/06 "Users and roles")."""
from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from apps.core.models import AuditLog

from .factories import make_user

URL = "/api/v1/users/"
STRONG = "Kerala-prints-2026"


class UsersApiTests(APITestCase):
    def setUp(self):
        self.boss = User.objects.create_superuser("boss", password=STRONG)
        self.client.force_authenticate(self.boss)

    def create(self, **over):
        body = {"username": "anu", "password": STRONG, "role": "Production Manager", "first_name": "Anu", **over}
        return self.client.post(URL, body, format="json")

    def test_create_user_with_a_role_who_can_then_sign_in(self):
        res = self.create()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["username"], res.data["role"], res.data["is_active"]),
                         ("anu", "Production Manager", True))
        self.assertNotIn("password", res.data)
        user = User.objects.get(username="anu")
        self.assertFalse(user.is_staff)  # Django admin stays superuser-only
        self.client.force_authenticate(None)
        login = self.client.post("/api/v1/auth/login/", {"username": "anu", "password": STRONG}, format="json")
        self.assertEqual((login.data["role"], login.data["is_superuser"]), ("Production Manager", False))
        self.assertIn("production.run_printbatch", login.data["permissions"])
        row = AuditLog.objects.get(table_name="auth_user", row_id=str(user.pk), action="create")
        self.assertEqual(row.actor, self.boss)
        self.assertNotIn("password", str(row.after_json).lower())

    def test_create_refuses_weak_password_taken_name_and_unknown_role(self):
        res = self.create(password="123")
        self.assertEqual(res.status_code, 400)
        self.assertIn("password", res.data["error"]["fields"])
        self.create()
        res = self.create(username="ANU")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["username"]))
        res = self.create(username="ben", role="Wizard")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["role"]))
        self.assertFalse(User.objects.filter(username="ben").exists())

    def test_change_role_and_profile(self):
        uid = self.create().data["id"]
        res = self.client.patch(f"{URL}{uid}/", {"role": "Packing", "email": "anu@example.com"}, format="json")
        self.assertEqual((res.status_code, res.data["role"], res.data["email"]), (200, "Packing", "anu@example.com"))
        self.assertEqual(list(User.objects.get(pk=uid).groups.values_list("name", flat=True)), ["Packing"])
        row = AuditLog.objects.filter(table_name="auth_user", row_id=str(uid), action="update").latest("id")
        self.assertEqual((row.before_json["role"], row.after_json["role"]), ("Production Manager", "Packing"))

    def test_deactivate_signs_out_and_reactivate_lets_back_in(self):
        uid = self.create().data["id"]
        token = Token.objects.create(user_id=uid)
        res = self.client.post(f"{URL}{uid}/deactivate/")
        self.assertEqual((res.status_code, res.data["is_active"]), (200, False))
        self.assertFalse(Token.objects.filter(pk=token.pk).exists())
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        self.assertEqual(self.client.get("/api/v1/me/").status_code, 401)
        login = self.client.post("/api/v1/auth/login/", {"username": "anu", "password": STRONG}, format="json")
        self.assertEqual(login.status_code, 401)
        self.client.credentials()
        self.client.force_authenticate(self.boss)
        self.assertTrue(self.client.post(f"{URL}{uid}/reactivate/").data["is_active"])

    def test_set_password_signs_the_user_out(self):
        uid = self.create().data["id"]
        Token.objects.create(user_id=uid)
        self.assertEqual(self.client.post(f"{URL}{uid}/set-password/", {"password": "x"}, format="json").status_code, 400)
        res = self.client.post(f"{URL}{uid}/set-password/", {"password": "New-shop-pass-77"}, format="json")
        self.assertEqual(res.status_code, 200)
        user = User.objects.get(pk=uid)
        self.assertTrue(user.check_password("New-shop-pass-77"))
        self.assertFalse(Token.objects.filter(user=user).exists())
        row = AuditLog.objects.filter(table_name="auth_user", row_id=str(uid)).latest("id")
        self.assertEqual(row.after_json["password_changed"], True)
        self.assertNotIn("New-shop", str(row.after_json))

    def test_nobody_locks_themselves_out(self):
        owner = make_user("second", "Owner")
        self.client.force_authenticate(owner)
        res = self.client.post(f"{URL}{owner.pk}/deactivate/")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "self_change"))
        res = self.client.patch(f"{URL}{owner.pk}/", {"role": "Packing"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "self_change"))
        res = self.client.patch(f"{URL}{owner.pk}/", {"first_name": "Second"}, format="json")
        self.assertEqual(res.status_code, 200)  # own name is fine

    def test_superusers_are_protected(self):
        self.client.force_authenticate(make_user("second", "Owner"))
        for call in (lambda: self.client.post(f"{URL}{self.boss.pk}/deactivate/"),
                     lambda: self.client.patch(f"{URL}{self.boss.pk}/", {"role": "Packing"}, format="json"),
                     lambda: self.client.post(f"{URL}{self.boss.pk}/set-password/", {"password": STRONG},
                                              format="json")):
            res = call()
            self.assertEqual((res.status_code, res.data["error"]["code"]), (403, "superuser_protected"))
        self.assertTrue(User.objects.get(pk=self.boss.pk).is_active)

    def test_last_superuser_stays_active(self):
        # the self and superuser rules already cover the API; this is the service's own safety net
        from apps.core import users
        from apps.core.exceptions import DomainError

        retired = User.objects.create_superuser("retired", password=STRONG)
        retired.is_active = False
        retired.save()
        with self.assertRaises(DomainError) as ctx:
            users.set_active(actor=retired, user_id=self.boss.pk, active=False)
        self.assertEqual(ctx.exception.code, "last_superuser")

    def test_me_says_who_is_a_superuser(self):
        self.assertTrue(self.client.get("/api/v1/me/").data["is_superuser"])

    def test_setting_the_same_role_strips_extra_groups(self):
        from django.contrib.auth.models import Group

        uid = self.create(role="Packing").data["id"]
        User.objects.get(pk=uid).groups.add(Group.objects.get(name="Support"))
        res = self.client.patch(f"{URL}{uid}/", {"role": "Packing"}, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(list(User.objects.get(pk=uid).groups.values_list("name", flat=True)), ["Packing"])
        row = AuditLog.objects.filter(table_name="auth_user", row_id=str(uid), action="update").latest("id")
        self.assertEqual(row.after_json["groups"], ["Packing"])

    def test_role_of_a_superuser_is_not_changed_here(self):
        other = User.objects.create_superuser("boss2", password=STRONG)
        res = self.client.patch(f"{URL}{other.pk}/", {"role": "Packing"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "superuser_role"))

    def test_same_name_at_the_same_moment_is_a_400(self):
        from unittest import mock

        with mock.patch("apps.core.users.User.objects.filter") as flt:
            flt.return_value.exists.return_value = False  # both requests passed the check
            User.objects.create_user("anu", password=STRONG)
            res = self.create()
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["username"]))

    def test_list_shows_roles_and_superusers_as_owner(self):
        self.create()
        rows = {r["username"]: r for r in self.client.get(URL).data["results"]}
        self.assertEqual((rows["boss"]["role"], rows["boss"]["is_superuser"]), ("Owner", True))
        self.assertEqual(rows["anu"]["role"], "Production Manager")

    def test_roles_list_what_each_allows(self):
        self.create()
        roles = {r["name"]: r for r in self.client.get("/api/v1/roles/").data}
        self.assertEqual(roles["Production Manager"]["users"], 1)
        self.assertIn("production.qc_printbatch", roles["Production Manager"]["permissions"])
        self.assertNotIn("sales.view_salesorder", roles["Production Manager"]["permissions"])

    def test_only_roles_with_user_permissions_get_in(self):
        uid = self.create().data["id"]
        for role in ("Production", "Packing", "Support"):
            self.client.force_authenticate(make_user(role.lower(), role))
            for method, path in (("get", URL), ("get", f"{URL}{uid}/"), ("post", URL), ("patch", f"{URL}{uid}/"),
                                 ("post", f"{URL}{uid}/deactivate/"), ("post", f"{URL}{uid}/set-password/"),
                                 ("get", "/api/v1/roles/")):
                with self.subTest(role=role, call=f"{method} {path}"):
                    self.assertEqual(getattr(self.client, method)(path, {}, format="json").status_code, 403)
        self.client.force_authenticate(make_user("owner2", "Owner"))
        self.assertEqual(self.client.get(URL).status_code, 200)
