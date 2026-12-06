"""Inbound payment webhook: POST /api/v1/hooks/razorpay/ (docs/06 "Webhooks and integrations").

Verify first (401, nothing stored), store the raw event, answer 200 at once, apply after commit in the
`apply_sync_event` task. Payment rules live in `apps.sales.services.apply_payment_event`.
"""
from django.db import transaction
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import sync
from apps.core.exceptions import DomainError
from apps.core.models import SyncEvent
from apps.core.permissions import HookSignaturePermission, SignatureAuthentication
from apps.sales import payments

SOURCE = "razorpay"
SIGNATURE_HEADER = "X-Razorpay-Signature"
EVENT_ID_HEADER = "X-Razorpay-Event-Id"


class RazorpayHookView(APIView):
    authentication_classes = [SignatureAuthentication]
    permission_classes = [HookSignaturePermission]  # signed hook: the signature replaces the role check
    parser_classes = [JSONParser]  # stored as-is and read again when applied, so JSON only

    def verify_signature(self, request):
        # the raw bytes, before DRF parses them: a re-serialised body would never match
        return payments.get_gateway().verify_webhook(request.body, request.headers.get(SIGNATURE_HEADER, ""))

    def post(self, request):
        from apps.core.tasks import apply_sync_event

        if not isinstance(request.data, dict) or not isinstance(request.data.get("event"), str):
            raise DomainError("bad_payload", "Expected a Razorpay event object", status_code=400)
        external_id = request.headers.get(EVENT_ID_HEADER, "").strip() or _fallback_id(request.data)
        max_len = SyncEvent._meta.get_field("external_id").max_length
        if not external_id or len(external_id) > max_len:
            raise DomainError("bad_payload", f"Event id must be 1 to {max_len} characters", status_code=400)
        event = sync.record_event(SOURCE, external_id, request.data)
        if event is None:
            return Response({"status": "duplicate"})
        transaction.on_commit(lambda: apply_sync_event.delay(event.pk))
        return Response({"status": "received", "event": event.pk})


def _fallback_id(data: dict) -> str:
    """Razorpay always sends X-Razorpay-Event-Id; without it the event name and payment id identify it."""
    payment = ((data.get("payload") or {}).get("payment") or {}).get("entity") or {}
    return f"{data['event']}:{payment.get('id', '')}" if payment.get("id") else ""


def apply_razorpay_event(event):
    from apps.sales.services import apply_payment_event

    apply_payment_event(event.payload_json)


def register_handlers():
    """Called from StoreConfig.ready()."""
    sync.register(SOURCE)(apply_razorpay_event)
