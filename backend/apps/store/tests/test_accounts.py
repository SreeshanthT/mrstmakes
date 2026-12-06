"""Store customer accounts (#337): sign-in by code and by password, the address book, own orders, and sessions kept
apart from staff."""
import datetime
import re
from unittest import mock

from django.core import mail
from django.contrib.auth.hashers import make_password
from django.core.cache import cache
from django.test import override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient, APITestCase

from apps.core.tests.factories import make_user
from apps.sales.models import Channel, Customer, SalesOrder
from apps.store import accounts
from apps.store.models import StoreAccount, StoreAddress, StoreLoginCode, StoreSession
from apps.store.tests.helpers import sign_in
from apps.store.tests.test_orders import OrderFixture

BASE = "/api/v1/store/account/"
SHIP = {"name": "Anu Thomas", "phone": "9847012345",
        "address": {"line1": "12 MG Road", "line2": "", "city": "Kochi", "state": "Kerala", "pin": "682011"}}


@override_settings(TURNSTILE_ALLOW_FAKE=True, TURNSTILE_SECRET="",
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SignInTests(APITestCase):
    def setUp(self):
        cache.clear()

    def ask(self, email="Anu@Example.com"):
        return self.client.post(f"{BASE}code/", {"email": email, "turnstile_token": "test-pass"}, format="json")

    def last_code(self):
        return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)

    def test_a_code_signs_in_makes_the_account_and_links_earlier_orders(self):
        website = Channel.objects.get_or_create(code="website", defaults={"kind": Channel.Kind.STORE})[0]
        guest = Customer.objects.create(name="Anu", email="ANU@example.com", source_channel=website)
        self.assertEqual(self.ask().status_code, 200)
        self.assertEqual(mail.outbox[-1].to, ["anu@example.com"])
        code = self.last_code()
        self.assertNotIn(code, StoreLoginCode.objects.get().code_hash)  # only its HMAC is kept
        res = self.client.post(f"{BASE}verify/", {"email": "anu@example.com", "code": code}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["account"]["email"], res.data["account"]["has_password"]),
                         ("anu@example.com", False))
        cookie = res.cookies[accounts.COOKIE]
        self.assertTrue(cookie["httponly"])
        self.assertEqual((cookie["samesite"], cookie["path"]), ("Lax", "/api/v1/store/"))
        self.assertNotEqual(StoreSession.objects.get().key_hash, cookie.value)  # the table keeps a hash
        self.assertEqual(self.client.get(BASE).data["account"]["email"], "anu@example.com")
        guest.refresh_from_db()
        self.assertEqual(guest.store_account.email, "anu@example.com")
        # used once
        again = self.client.post(f"{BASE}verify/", {"email": "anu@example.com", "code": code}, format="json")
        self.assertEqual((again.status_code, again.data["error"]["code"]), (400, "bad_code"))
        # signing out ends the session
        self.assertEqual(self.client.post(f"{BASE}logout/", {}, format="json").status_code, 200)
        self.assertIsNone(self.client.get(BASE).data["account"])
        self.assertFalse(StoreSession.objects.exists())

    def test_five_wrong_tries_kill_a_code_and_an_old_code_expires(self):
        self.ask()
        code = self.last_code()
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            res = self.client.post(f"{BASE}verify/", {"email": "anu@example.com", "code": wrong}, format="json")
            self.assertEqual(res.status_code, 400)
        res = self.client.post(f"{BASE}verify/", {"email": "anu@example.com", "code": code}, format="json")
        self.assertEqual(res.data["error"]["code"], "bad_code")
        self.ask()
        StoreLoginCode.objects.update(expires_at=timezone.now() - datetime.timedelta(seconds=1))
        res = self.client.post(f"{BASE}verify/", {"email": "anu@example.com", "code": self.last_code()},
                               format="json")
        self.assertEqual(res.data["error"]["code"], "bad_code")
        self.assertFalse(StoreAccount.objects.exists())

    def test_codes_are_limited_per_email_and_turnstile_is_needed(self):
        for _ in range(accounts.CODES_PER_HOUR):
            self.assertEqual(self.ask().status_code, 200)
        res = self.ask()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (429, "too_many_codes"))
        with override_settings(TURNSTILE_ALLOW_FAKE=False):
            self.assertEqual(self.ask("other@example.com").status_code, 400)

    def test_a_mail_server_failure_is_said(self):
        with mock.patch("django.core.mail.EmailMultiAlternatives.send", side_effect=OSError("down")):
            res = self.ask()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (503, "email_failed"))

    def test_password_set_login_change_and_reset_by_code(self):
        account = sign_in(self.client)  # by a code
        res = self.client.post(f"{BASE}password/", {"new_password": "short"}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["new_password"]))
        res = self.client.post(f"{BASE}password/", {"new_password": "lotus-frame-2026"}, format="json")
        self.assertEqual((res.status_code, res.data["account"]["has_password"]), (200, True))
        other = APIClient()
        res = other.post(f"{BASE}login/", {"email": "ANU@example.com", "password": "lotus-frame-2026"},
                         format="json")
        self.assertEqual(res.status_code, 200, res.data)
        # a password session needs the current password to change it
        res = other.post(f"{BASE}password/", {"new_password": "another-frame-77"}, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["current_password"]))
        res = other.post(f"{BASE}password/", {"current_password": "lotus-frame-2026",
                                              "new_password": "another-frame-77"}, format="json")
        self.assertEqual(res.status_code, 200)
        # the other browser (the code session) was signed out by the change
        self.assertIsNone(self.client.get(BASE).data["account"])
        self.assertEqual(StoreSession.objects.filter(account=account).count(), 1)
        # wrong password and unknown email: the same answer
        for body in ({"email": "anu@example.com", "password": "lotus-frame-2026"},
                     {"email": "nobody@example.com", "password": "another-frame-77"}):
            res = APIClient().post(f"{BASE}login/", body, format="json")
            self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "bad_credentials"))

    def test_profile_and_address_book(self):
        sign_in(self.client)
        res = self.client.patch(BASE, {"name": " Anu  Thomas ", "phone": "+91 98470 12345"}, format="json")
        self.assertEqual((res.data["account"]["name"], res.data["account"]["phone"]), ("Anu Thomas", "9847012345"))
        first = self.client.post(f"{BASE}addresses/", SHIP, format="json")
        self.assertEqual((first.status_code, first.data["is_default"]), (201, True))
        second = self.client.post(f"{BASE}addresses/", {**SHIP, "name": "Office", "is_default": True},
                                  format="json")
        rows = self.client.get(f"{BASE}addresses/").data
        self.assertEqual([(r["name"], r["is_default"]) for r in rows], [("Office", True), ("Anu Thomas", False)])
        self.assertEqual(rows[0]["address"]["pin"], "682011")
        res = self.client.post(f"{BASE}addresses/", {**SHIP, "address": {**SHIP["address"], "pin": "12"}},
                               format="json")
        self.assertEqual(res.status_code, 400)
        # removing the default makes the other one the default
        self.assertEqual(self.client.delete(f"{BASE}addresses/{second.data['id']}/").status_code, 204)
        self.assertTrue(StoreAddress.objects.get(pk=first.data["id"]).is_default)
        # another account's address is not found
        other = APIClient()
        sign_in(other, "someone@example.com")
        self.assertEqual(other.delete(f"{BASE}addresses/{first.data['id']}/").status_code, 404)

    def test_an_address_is_changed_whole_and_the_book_holds_ten(self):
        sign_in(self.client)
        row = self.client.post(f"{BASE}addresses/", SHIP, format="json").data
        res = self.client.patch(f"{BASE}addresses/{row['id']}/", {"name": "Anu T"}, format="json")
        self.assertEqual((res.status_code, res.data["name"], res.data["address"]["city"]), (200, "Anu T", "Kochi"))
        res = self.client.patch(f"{BASE}addresses/{row['id']}/", {"address": {"city": "Thrissur"}}, format="json")
        self.assertEqual(res.status_code, 400)  # a part of an address is never taken: the whole one is
        res = self.client.patch(f"{BASE}addresses/{row['id']}/", {"address": {**SHIP["address"], "city": "Thrissur",
                                                                               "pin": "680001"}}, format="json")
        self.assertEqual((res.status_code, res.data["address"]["city"]), (200, "Thrissur"))
        for n in range(9):
            self.assertEqual(self.client.post(f"{BASE}addresses/", {**SHIP, "name": f"N{n}"}, format="json")
                             .status_code, 201)
        res = self.client.post(f"{BASE}addresses/", SHIP, format="json")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["address"]))

    def test_a_closed_account_cannot_sign_in_and_no_code_is_a_bad_code(self):
        res = self.client.post(f"{BASE}verify/", {"email": "anu@example.com", "code": "123456"}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "bad_code"))
        account = sign_in(APIClient())
        account.password = make_password("lotus-frame-2026")
        account.active = False
        account.save()
        self.ask()
        res = self.client.post(f"{BASE}verify/", {"email": "anu@example.com", "code": self.last_code()},
                               format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (403, "account_closed"))
        self.assertIsNotNone(StoreLoginCode.objects.get().used_at)
        res = self.client.post(f"{BASE}login/", {"email": "anu@example.com", "password": "lotus-frame-2026"},
                               format="json")
        self.assertEqual(res.data["error"]["code"], "bad_credentials")

    def test_codes_are_capped_per_day(self):
        StoreLoginCode.objects.bulk_create([
            StoreLoginCode(email="anu@example.com", code_hash="x", expires_at=timezone.now())
            for _ in range(accounts.CODES_PER_DAY)])
        StoreLoginCode.objects.update(created_at=timezone.now() - datetime.timedelta(hours=3))
        self.assertEqual(self.ask().status_code, 429)

    def test_the_throttle_counts_per_ip_also_when_signed_in(self):
        from rest_framework.test import APIRequestFactory

        from apps.store.views import AccountLoginView, StoreIPThrottle

        throttle = StoreIPThrottle()
        throttle.scope = "store_account_login"
        request = APIRequestFactory().post("/x", REMOTE_ADDR="10.0.0.9")
        request.user = StoreAccount(pk=7, email="a@example.com")
        self.assertEqual(throttle.get_cache_key(request, AccountLoginView()), "throttle_store_account_login_10.0.0.9")

    def test_signed_out_and_staff_are_refused(self):
        for path in ("addresses/", "orders/"):
            res = self.client.get(f"{BASE}{path}")
            self.assertEqual((res.status_code, res.data["error"]["code"]), (401, "sign_in_required"))
        # a staff token is never read by the account views
        staff = make_user()
        token = Token.objects.create(user=staff)
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {token.key}")
        self.assertEqual(self.client.get(f"{BASE}orders/").status_code, 401)
        self.assertIsNone(self.client.get(BASE).data["account"])
        # and the account cookie is never read by the staff API
        self.client.credentials()
        sign_in(self.client)
        self.assertEqual(self.client.get("/api/v1/orders/").status_code, 401)
        # a form post (not JSON) is refused
        res = self.client.post(f"{BASE}addresses/", {"name": "x"})
        self.assertEqual(res.status_code, 415)


class AccountCheckoutTests(OrderFixture):
    def test_signed_out_cannot_order(self):
        self.client.cookies.clear()
        res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (401, "sign_in_required"))
        self.assertFalse(SalesOrder.objects.exists())

    def test_the_order_is_the_accounts_and_its_address_is_saved(self):
        res = self.order(email="someone-else@example.com")
        self.assertEqual(res.status_code, 201, res.data)
        order = SalesOrder.objects.get(order_no=res.data["order_no"])
        self.assertEqual((order.customer.store_account, order.customer.email), (self.account, "anu@example.com"))
        self.assertEqual(list(StoreAddress.objects.filter(account=self.account).values_list("city", "pincode")),
                         [("Kochi", "682011")])
        self.order()  # placed again: the same address is not saved twice
        self.assertEqual(StoreAddress.objects.filter(account=self.account).count(), 1)
        # the account's orders list it; another account sees nothing and cannot take the quote over
        orders = self.client.get(f"{BASE}orders/").data
        self.assertEqual([(o["order_no"], o["items"][0]["qty"]) for o in orders], [(order.order_no, 1)])
        # an order placed before the account existed shows once its email signs in by code
        guest = SalesOrder.objects.get(pk=order.pk).customer
        Customer.objects.filter(pk=guest.pk).update(store_account=None)
        StoreAccount.objects.filter(pk=self.account.pk).delete()
        self.client.cookies.clear()
        StoreLoginCode.objects.create(email="anu@example.com",
                                      code_hash=accounts._code_hash("anu@example.com", "424242"),
                                      expires_at=timezone.now() + datetime.timedelta(minutes=5))
        self.client.post(f"{BASE}verify/", {"email": "anu@example.com", "code": "424242"}, format="json")
        self.assertEqual([o["order_no"] for o in self.client.get(f"{BASE}orders/").data], [order.order_no])
        self.account = StoreAccount.objects.get(email="anu@example.com")
        self.client.cookies.clear()
        sign_in(self.client, "someone@example.com")
        self.assertEqual(self.client.get(f"{BASE}orders/").data, [])
        res = self.order()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "order_exists"))
        # staff see that the customer has an account, never which or its secrets
        self.client.cookies.clear()
        self.client.force_authenticate(make_user())
        detail = self.client.get(f"/api/v1/orders/{order.pk}/").data
        self.assertTrue(detail["customer_has_account"])
        customer = self.client.get(f"/api/v1/customers/{order.customer_id}/").data
        self.assertTrue(customer["has_account"])
        self.assertNotIn("store_account", customer)
