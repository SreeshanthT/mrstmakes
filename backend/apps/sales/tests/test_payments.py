"""Payment gateway clients (apps/sales/payments; #174). No network: urlopen is mocked."""
import base64
import hashlib
import hmac
import io
import json
import urllib.error
from unittest import mock

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase, override_settings

from apps.core.exceptions import DomainError
from apps.sales import payments
from apps.sales.payments import fake
from apps.sales.payments.razorpay import ORDERS_URL, RazorpayGateway

# HMAC-SHA256 (hex) worked out once, outside the code under test
WEBHOOK_BODY = b'{"event":"payment.captured"}'
WEBHOOK_SIG = "f9e9a176ca79a0893e8bc89c6eb33075ffe1efcce50a96032070742e43281be3"
PAYMENT_SIG = "d0ff67f73c2262334a33f0674ac68b30d8228b4a6a9d9bded2c40fac6bf3bc03"
KEYS = dict(RAZORPAY_KEY_ID="rzp_test_abc", RAZORPAY_KEY_SECRET="key_secret_456",
            RAZORPAY_WEBHOOK_SECRET="whsec_test_123")


class Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def answer(data) -> Answer:
    return Answer(json.dumps(data).encode())


@override_settings(**KEYS)
class RazorpaySignatureTests(SimpleTestCase):
    def test_webhook_signature(self):
        gateway = RazorpayGateway()
        self.assertTrue(gateway.verify_webhook(WEBHOOK_BODY, WEBHOOK_SIG))
        self.assertTrue(gateway.verify_webhook(WEBHOOK_BODY, WEBHOOK_SIG.upper()))  # hex case does not matter
        self.assertFalse(gateway.verify_webhook(WEBHOOK_BODY + b" ", WEBHOOK_SIG))  # tampered body
        self.assertFalse(gateway.verify_webhook(WEBHOOK_BODY, WEBHOOK_SIG[:-1] + "0"))
        self.assertFalse(gateway.verify_webhook(WEBHOOK_BODY, ""))
        self.assertFalse(gateway.verify_webhook(WEBHOOK_BODY, None))
        self.assertFalse(gateway.verify_webhook(WEBHOOK_BODY, "é" + WEBHOOK_SIG[1:]))  # header text from anyone
        self.assertFalse(gateway.verify_webhook(WEBHOOK_BODY.decode(), WEBHOOK_SIG))  # only the raw bytes count

    def test_checkout_signature(self):
        gateway = RazorpayGateway()
        self.assertTrue(gateway.verify_payment_signature("order_IluGWxBm9U8zJ8", "pay_IH4NVgf4Dreq1l", PAYMENT_SIG))
        self.assertFalse(gateway.verify_payment_signature("order_other", "pay_IH4NVgf4Dreq1l", PAYMENT_SIG))
        self.assertFalse(gateway.verify_payment_signature("order_IluGWxBm9U8zJ8", "", PAYMENT_SIG))
        self.assertFalse(gateway.verify_payment_signature("order_IluGWxBm9U8zJ8", "pay_IH4NVgf4Dreq1l", "ü" * 64))

    @override_settings(RAZORPAY_WEBHOOK_SECRET="")
    def test_no_secret_never_passes(self):
        empty_key_sig = hmac.new(b"", WEBHOOK_BODY, hashlib.sha256).hexdigest()
        self.assertFalse(RazorpayGateway().verify_webhook(WEBHOOK_BODY, empty_key_sig))


@override_settings(**KEYS)
class RazorpayOrderTests(SimpleTestCase):
    def test_create_order_sends_the_payload(self):
        with mock.patch("urllib.request.urlopen", return_value=answer(
                {"id": "order_RZP1", "amount": 34900, "currency": "INR", "status": "created"})) as urlopen:
            order = RazorpayGateway().create_order(34900, "MST-10001", {"order": 7})
        self.assertEqual((order.id, order.amount_paise, order.currency), ("order_RZP1", 34900, "INR"))
        request = urlopen.call_args.args[0]
        self.assertEqual((request.full_url, request.get_method()), (ORDERS_URL, "POST"))
        self.assertEqual(json.loads(request.data), {"amount": 34900, "currency": "INR", "receipt": "MST-10001",
                                                    "notes": {"order": "7"}})
        auth = request.get_header("Authorization")
        self.assertEqual(base64.b64decode(auth.removeprefix("Basic ")).decode(), "rzp_test_abc:key_secret_456")
        self.assertEqual(urlopen.call_args.kwargs["timeout"], 10)

    def test_gateway_failures_are_502_payment_unavailable(self):
        refusal = json.dumps({"error": {"code": "BAD_REQUEST_ERROR", "description": "receipt is too long"}}).encode()
        failures = {
            "http error": urllib.error.HTTPError(ORDERS_URL, 400, "Bad Request", {}, io.BytesIO(refusal)),
            "http error, no body": urllib.error.HTTPError(ORDERS_URL, 401, "Unauthorized", {}, io.BytesIO(b"")),
            "timeout": TimeoutError("timed out"),
            "network": urllib.error.URLError("no route"),
            "bad json": Answer(b"<html>"),
            "wrong amount": answer({"id": "order_RZP2", "amount": 100}),
            "no id": answer({"amount": 34900}),
        }
        for what, outcome in failures.items():
            with self.subTest(what), override_settings(PAYMENT_GATEWAY="razorpay"):
                effect = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
                with mock.patch("urllib.request.urlopen", **effect), self.assertRaises(DomainError) as ctx,                         self.assertLogs("apps.sales.payments", "WARNING") as logs:
                    payments.create_payment_order(34900, "MST-10001")
                self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("payment_unavailable", 502))
                said = " ".join(logs.output) + str(ctx.exception) + str(ctx.exception.__cause__)
                self.assertNotIn("key_secret_456", said)  # never a key in a log or an error
                self.assertNotIn(base64.b64encode(b"rzp_test_abc:key_secret_456").decode(), said)
                if what == "http error":
                    self.assertIn("BAD_REQUEST_ERROR: receipt is too long", said)  # Razorpay's reason is kept

    def test_bad_amount_and_missing_keys_are_refused_without_a_call(self):
        with mock.patch("urllib.request.urlopen") as urlopen:
            for amount in (0, 99, 349.0, True, "34900"):
                with self.subTest(amount), self.assertRaises(ValueError):  # our bug, not a gateway outage
                    RazorpayGateway().create_order(amount, "MST-1")
            with override_settings(RAZORPAY_KEY_SECRET=""), self.assertRaises(payments.PaymentError):
                RazorpayGateway().create_order(34900, "MST-1")
        urlopen.assert_not_called()


class GatewayChoiceTests(SimpleTestCase):
    @override_settings(PAYMENT_GATEWAY="fake", PAYMENT_ALLOW_FAKE=False)
    def test_fake_is_refused_in_production_mode(self):
        with self.assertRaises(ImproperlyConfigured):
            payments.get_gateway()

    @override_settings(PAYMENT_GATEWAY="paypal")
    def test_unknown_gateway(self):
        with self.assertRaises(ImproperlyConfigured):
            payments.get_gateway()

    @override_settings(PAYMENT_GATEWAY="razorpay", PAYMENT_ALLOW_FAKE=False)
    def test_razorpay_is_chosen(self):
        self.assertIsInstance(payments.get_gateway(), RazorpayGateway)


@override_settings(PAYMENT_GATEWAY="fake", PAYMENT_ALLOW_FAKE=True, PAYMENT_FAKE_FAIL=False,
                   RAZORPAY_KEY_SECRET="", RAZORPAY_WEBHOOK_SECRET="")
class FakeGatewayTests(SimpleTestCase):
    def test_orders_and_signatures(self):
        a = payments.create_payment_order(34900, "MST-1")
        b = payments.create_payment_order(34900, "MST-2")
        self.assertTrue(a.id.startswith("order_FAKE"))
        self.assertNotEqual(a.id, b.id)
        gateway = payments.get_gateway()
        self.assertTrue(gateway.verify_webhook(b"{}", fake.sign_webhook(b"{}")))
        self.assertFalse(gateway.verify_webhook(b"{ }", fake.sign_webhook(b"{}")))
        self.assertTrue(gateway.verify_payment_signature(a.id, "pay_1", fake.sign_payment(a.id, "pay_1")))
        self.assertFalse(gateway.verify_payment_signature(b.id, "pay_1", fake.sign_payment(a.id, "pay_1")))

    @override_settings(PAYMENT_FAKE_FAIL=True)
    def test_fails_on_demand(self):
        with self.assertRaises(DomainError) as ctx:
            payments.create_payment_order(34900, "MST-1")
        self.assertEqual(ctx.exception.code, "payment_unavailable")
