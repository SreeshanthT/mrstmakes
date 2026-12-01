"""Razorpay (Orders API and webhooks). Keys come from RAZORPAY_KEY_ID / RAZORPAY_KEY_SECRET and the webhook
secret from RAZORPAY_WEBHOOK_SECRET (set in the Razorpay dashboard)."""
import base64
import json
import urllib.error
import urllib.request

from django.conf import settings

from .base import GatewayOrder, PaymentError, PaymentGateway, check_amount, hmac_ok

ORDERS_URL = "https://api.razorpay.com/v1/orders"
TIMEOUT_SECONDS = 10
MAX_ANSWER_BYTES = 64 * 1024


def _reason(exc: urllib.error.HTTPError) -> str:
    """Razorpay's own error text (code and description; never a key), and the response closed."""
    try:
        error = json.loads(exc.read(MAX_ANSWER_BYTES).decode("utf-8")).get("error") or {}
        text = ": ".join(str(error[k])[:200] for k in ("code", "description") if error.get(k))
    except Exception:  # noqa: BLE001 - the reason is a courtesy; the failure is reported either way
        text = ""
    finally:
        exc.close()
    return f": {text}" if text else ""


class RazorpayGateway(PaymentGateway):
    name = "razorpay"

    def _keys(self) -> tuple[str, str]:
        key_id, key_secret = settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET
        if not key_id or not key_secret:
            raise PaymentError("Razorpay keys are not set (RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET)")
        return key_id, key_secret

    def create_order(self, amount_paise, receipt, notes=None) -> GatewayOrder:
        check_amount(amount_paise)
        key_id, key_secret = self._keys()
        body = json.dumps({"amount": amount_paise, "currency": "INR", "receipt": str(receipt)[:40],
                           "notes": {str(k): str(v) for k, v in (notes or {}).items()}}).encode()
        auth = base64.b64encode(f"{key_id}:{key_secret}".encode()).decode()
        request = urllib.request.Request(ORDERS_URL, data=body, method="POST", headers={
            "Content-Type": "application/json", "Authorization": f"Basic {auth}"})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed https URL
                answer = json.loads(response.read(MAX_ANSWER_BYTES).decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise PaymentError(f"Razorpay refused the order (HTTP {exc.code}){_reason(exc)}") from exc
        except (OSError, ValueError) as exc:  # network, timeout, TLS, bad JSON
            raise PaymentError(f"Razorpay could not be reached: {exc.__class__.__name__}") from exc
        if not (isinstance(answer, dict) and isinstance(answer.get("id"), str) and answer["id"]
                and answer.get("amount") == amount_paise):
            raise PaymentError("Razorpay answered with an unexpected order")
        return GatewayOrder(id=answer["id"], amount_paise=amount_paise, currency=answer.get("currency", "INR"))

    def verify_webhook(self, body, signature) -> bool:
        return hmac_ok(settings.RAZORPAY_WEBHOOK_SECRET, body, signature)

    def verify_payment_signature(self, order_id, payment_id, signature) -> bool:
        if not order_id or not payment_id:
            return False
        return hmac_ok(settings.RAZORPAY_KEY_SECRET, f"{order_id}|{payment_id}".encode(), signature)
