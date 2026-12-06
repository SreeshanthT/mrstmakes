"""Payment gateway clients. Services call `get_gateway()` / `create_payment_order()`, never a client directly.

A new gateway is one more PaymentGateway subclass registered in GATEWAYS; nothing else changes.
"""
import logging

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.core.exceptions import DomainError

from .base import GatewayOrder, PaymentError, PaymentGateway
from .fake import FakeGateway
from .razorpay import RazorpayGateway

log = logging.getLogger(__name__)

GATEWAYS: dict[str, type[PaymentGateway]] = {"fake": FakeGateway, "razorpay": RazorpayGateway}

__all__ = ["GatewayOrder", "PaymentError", "PaymentGateway", "gateway_ready", "get_gateway", "create_payment_order"]


def get_gateway() -> PaymentGateway:
    name = getattr(settings, "PAYMENT_GATEWAY", "fake") or "fake"
    if name not in GATEWAYS:
        raise ImproperlyConfigured(f"Unknown PAYMENT_GATEWAY {name!r}; known: {', '.join(sorted(GATEWAYS))}")
    if name == "fake" and not getattr(settings, "PAYMENT_ALLOW_FAKE", False):
        raise ImproperlyConfigured(
            "PAYMENT_GATEWAY is 'fake' but PAYMENT_ALLOW_FAKE is off: set PAYMENT_GATEWAY=razorpay for production"
        )
    return GATEWAYS[name]()


def gateway_ready() -> str:
    """Why online payment cannot be switched on, or "" when it can: Razorpay with all three keys, or the
    fake gateway where it is allowed (development)."""
    name = getattr(settings, "PAYMENT_GATEWAY", "fake") or "fake"
    if name == "fake":
        return "" if getattr(settings, "PAYMENT_ALLOW_FAKE", False) else "PAYMENT_GATEWAY is 'fake'"
    if name != "razorpay":
        return f"unknown PAYMENT_GATEWAY {name!r}"
    missing = [k for k in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET")
               if not getattr(settings, k, "")]
    return f"set {', '.join(missing)}" if missing else ""


def create_payment_order(amount_paise: int, receipt: str, notes: dict | None = None) -> GatewayOrder:
    """Open a payment order on the configured gateway. Any gateway failure becomes 502 payment_unavailable."""
    try:
        return get_gateway().create_order(amount_paise, receipt, notes)
    except PaymentError as exc:
        log.warning("Payment order could not be created: %s", exc)
        raise DomainError("payment_unavailable", "Online payment is not available right now. Please try again.",
                          status_code=502) from exc
