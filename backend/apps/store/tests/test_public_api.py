"""Public store API conventions: public permission, throttling, CORS, Turnstile (docs/06; #157)."""
import io
import json
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, APITestCase

from apps.core.exceptions import DomainError
from apps.core.permissions import PublicStorePermission
from apps.store import services
from apps.store.views import PublicStoreView

ORIGIN = "https://store.mrstmakes.com"


class NotFlaggedView(PublicStoreView):
    public_store = False  # the permission class alone must not open a view

    def get(self, request):
        return Response({"secret": True})


class ClientIpTests(SimpleTestCase):
    def test_client_ip_ignores_a_client_chosen_forwarded_header(self):
        from apps.store.views import client_ip

        request = APIRequestFactory().get("/", HTTP_X_FORWARDED_FOR="1.2.3.4", REMOTE_ADDR="203.0.113.9")
        self.assertEqual(client_ip(request), "203.0.113.9")

    def test_with_a_trusted_proxy_the_address_it_appended_is_used(self):
        from rest_framework.settings import api_settings

        from apps.store.views import client_ip

        request = APIRequestFactory().get("/", HTTP_X_FORWARDED_FOR="1.2.3.4, 198.51.100.7",
                                          REMOTE_ADDR="10.0.0.2")
        with mock.patch.object(api_settings, "NUM_PROXIES", 1):
            self.assertEqual(client_ip(request), "198.51.100.7")


class PublicPermissionTests(APITestCase):
    def setUp(self):
        cache.clear()

    def test_health_answers_without_a_token(self):
        res = self.client.get("/api/v1/store/health/")
        self.assertEqual((res.status_code, res.data), (200, {"status": "ok"}))

    def test_permission_class_without_the_flag_refuses(self):
        request = APIRequestFactory().get("/api/v1/store/not-flagged/")
        res = NotFlaggedView.as_view()(request)
        self.assertEqual(res.status_code, 403)
        self.assertFalse(PublicStorePermission().has_permission(request, object()))

    def test_staff_endpoints_still_need_a_login(self):
        res = self.client.get("/api/v1/products/")
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.data["error"]["code"], "not_authenticated")

    @override_settings(REST_FRAMEWORK={
        "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.TokenAuthentication"],
        "DEFAULT_PERMISSION_CLASSES": ["apps.core.permissions.RolePermission"],
        "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
        "DEFAULT_THROTTLE_RATES": {"store_read": "2/min"},
        "NUM_PROXIES": 0,
    })
    def test_throttle_answers_429_in_the_shared_shape(self):
        from rest_framework.settings import api_settings
        from rest_framework.throttling import ScopedRateThrottle

        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", api_settings.DEFAULT_THROTTLE_RATES):
            codes = [self.client.get("/api/v1/store/health/").status_code for _ in range(3)]
            res = self.client.get("/api/v1/store/health/")
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(res.status_code, 429)
        # a made-up X-Forwarded-For on each call is not a new client
        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", api_settings.DEFAULT_THROTTLE_RATES):
            spoofed = [self.client.get("/api/v1/store/health/", HTTP_X_FORWARDED_FOR=f"198.51.100.{i}").status_code
                       for i in range(3)]
        self.assertEqual(spoofed, [429, 429, 429])
        self.assertEqual(res.data["error"]["code"], "throttled")
        self.assertIn("Retry-After", res.headers)


@override_settings(CORS_ALLOWED_ORIGINS=[ORIGIN])
class CorsTests(APITestCase):
    def setUp(self):
        cache.clear()

    def test_store_answers_its_own_origin_only(self):
        res = self.client.get("/api/v1/store/health/", HTTP_ORIGIN=ORIGIN)
        self.assertEqual(res.headers.get("Access-Control-Allow-Origin"), ORIGIN)
        res = self.client.get("/api/v1/store/health/", HTTP_ORIGIN="https://evil.example")
        self.assertNotIn("Access-Control-Allow-Origin", res.headers)

    def test_preflight_for_the_store(self):
        res = self.client.options("/api/v1/store/health/", HTTP_ORIGIN=ORIGIN,
                                  HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST")
        self.assertEqual(res.headers.get("Access-Control-Allow-Origin"), ORIGIN)

    def test_staff_endpoints_get_no_cors_header(self):
        res = self.client.get("/api/v1/products/", HTTP_ORIGIN=ORIGIN)
        self.assertNotIn("Access-Control-Allow-Origin", res.headers)


def siteverify(body):
    response = mock.MagicMock()
    response.__enter__.return_value = io.BytesIO(json.dumps(body).encode())
    return response


@override_settings(TURNSTILE_SECRET="secret", TURNSTILE_ALLOW_FAKE=False)
class TurnstileTests(SimpleTestCase):
    def check_refused(self, token="real-token"):
        with self.assertRaises(DomainError) as ctx:
            services.verify_turnstile(token, "203.0.113.5")
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("captcha_failed", 400))

    def test_pass(self):
        with mock.patch.object(services.urllib.request, "urlopen", return_value=siteverify({"success": True})) as m:
            services.verify_turnstile("real-token", "203.0.113.5")
        sent = m.call_args.args[0].data.decode()
        self.assertIn("secret=secret", sent)
        self.assertIn("remoteip=203.0.113.5", sent)

    def test_fail(self):
        for body in ({"success": False, "error-codes": ["invalid-input-response"]}, {"success": "true"}, []):
            with self.subTest(body), \
                    mock.patch.object(services.urllib.request, "urlopen", return_value=siteverify(body)):
                self.check_refused()

    def test_network_error_refuses(self):
        with mock.patch.object(services.urllib.request, "urlopen", side_effect=OSError("down")):
            self.check_refused()

    def test_empty_or_odd_tokens_refuse_without_calling_out(self):
        with mock.patch.object(services.urllib.request, "urlopen") as m:
            for token in ("", None, 123, "x" * 3000):
                with self.subTest(repr(token)[:20]):
                    self.check_refused(token)
        m.assert_not_called()

    def test_fake_token_works_only_when_allowed_and_no_secret_is_set(self):
        with mock.patch.object(services.urllib.request, "urlopen") as m,                 self.assertLogs("apps.store.services", "ERROR") as logs:
            self.check_refused(services.FAKE_TOKEN)  # not allowed
            with override_settings(TURNSTILE_ALLOW_FAKE=True):
                self.check_refused(services.FAKE_TOKEN)  # allowed, but a real secret is set
        m.assert_not_called()  # never sent to Cloudflare
        self.assertIn("VITE_TURNSTILE_SITEKEY", logs.output[0])
        with override_settings(TURNSTILE_ALLOW_FAKE=True, TURNSTILE_SECRET=""), \
                mock.patch.object(services.urllib.request, "urlopen") as m:
            services.verify_turnstile(services.FAKE_TOKEN, None)
        m.assert_not_called()

    @override_settings(CORS_ALLOWED_ORIGINS=[ORIGIN, "http://localhost:5174"])
    def test_token_must_come_from_a_store_host(self):
        for host, ok in (("store.mrstmakes.com", True), ("localhost", True), ("evil.example", False), (None, False)):
            body = {"success": True, **({"hostname": host} if host else {})}
            with self.subTest(host), mock.patch.object(services.urllib.request, "urlopen",
                                                       return_value=siteverify(body)):
                if ok:
                    services.verify_turnstile("real-token", None)
                else:
                    self.check_refused()

    @override_settings(TURNSTILE_SECRET="")
    def test_no_secret_refuses(self):
        with mock.patch.object(services.urllib.request, "urlopen") as m:
            self.check_refused()
        m.assert_not_called()
