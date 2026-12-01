"""A gateway for development and tests. No network, no account, nothing is charged.

Set PAYMENT_FAKE_FAIL=1 (or override_settings) to make every create_order fail.
"""
import hashlib
import hmac
import secrets

from django.conf import settings

from .base import GatewayOrder, PaymentError, PaymentGateway, hmac_ok

# The fixed secrets are only reachable where the fake gateway is allowed (development and tests).
DEV_SECRET = "dev-payment-secret"


def _webhook_secret() -> str:
    return getattr(settings, "RAZORPAY_WEBHOOK_SECRET", "") or DEV_SECRET


def _key_secret() -> str:
    return getattr(settings, "RAZORPAY_KEY_SECRET", "") or DEV_SECRET


def sign_webhook(body: bytes) -> str:
    return hmac.new(_webhook_secret().encode(), body, hashlib.sha256).hexdigest()


def sign_payment(order_id: str, payment_id: str) -> str:
    return hmac.new(_key_secret().encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


class FakeGateway(PaymentGateway):
    name = "fake"

    def create_order(self, amount_paise, receipt, notes=None) -> GatewayOrder:
        if getattr(settings, "PAYMENT_FAKE_FAIL", False):
            raise PaymentError("Fake gateway set to fail (PAYMENT_FAKE_FAIL)")
        if not isinstance(amount_paise, int) or isinstance(amount_paise, bool) or amount_paise < 100:
            raise PaymentError(f"Amount must be whole paise, at least 100 (got {amount_paise!r})")
        return GatewayOrder(id=f"order_FAKE{secrets.token_hex(7)}", amount_paise=amount_paise)

    def verify_webhook(self, body, signature) -> bool:
        return hmac_ok(_webhook_secret(), body, signature)

    def verify_payment_signature(self, order_id, payment_id, signature) -> bool:
        if not order_id or not payment_id:
            return False
        return hmac_ok(_key_secret(), f"{order_id}|{payment_id}".encode(), signature)
