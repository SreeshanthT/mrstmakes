"""The one small interface every payment gateway client implements (docs/06-api-design.md).

Only gateway ids are ever stored (`sales_order.payment_ref`, `payment_id`); card or UPI details never reach us.
"""
import hashlib
import hmac
from abc import ABC, abstractmethod
from dataclasses import dataclass


def check_amount(amount_paise) -> None:
    """Whole paise, at least 100 (Rs 1). A wrong amount is a bug in our code, not a gateway outage: ValueError."""
    if not isinstance(amount_paise, int) or isinstance(amount_paise, bool) or amount_paise < 100:
        raise ValueError(f"Amount must be whole paise, at least 100 (got {amount_paise!r})")


class PaymentError(Exception):
    """The gateway could not be reached or refused the call. Callers see 502 payment_unavailable."""


@dataclass(frozen=True)
class GatewayOrder:
    id: str  # the gateway's order id, stored as sales_order.payment_ref
    amount_paise: int
    currency: str = "INR"


def hmac_ok(secret: str, message: bytes, signature: str) -> bool:
    """HMAC-SHA256 (hex) check in constant time. A missing secret, a missing or non-ASCII signature (headers come
    from anyone) or a message that is not raw bytes never passes."""
    if not secret or not isinstance(signature, str) or not signature or not signature.isascii():
        return False
    if not isinstance(message, (bytes, bytearray)):
        return False
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())


class PaymentGateway(ABC):
    name = ""

    @abstractmethod
    def create_order(self, amount_paise: int, receipt: str, notes: dict | None = None) -> GatewayOrder:
        """Open a payment order for `amount_paise`. Raise PaymentError on any failure."""

    @abstractmethod
    def verify_webhook(self, body: bytes, signature: str) -> bool:
        """True when the raw webhook body (`request.body`, bytes, never re-serialised) comes from the gateway."""

    @abstractmethod
    def verify_payment_signature(self, order_id: str, payment_id: str, signature: str) -> bool:
        """True when the checkout's success callback (order id, payment id) was signed by the gateway."""
