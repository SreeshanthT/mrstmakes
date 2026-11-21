"""Inbound shipping webhook: POST /api/v1/hooks/shipping/ (docs/06 "Webhooks and integrations").

Verify first (401, nothing stored), store the raw event, answer 200 at once, apply after commit
in the `apply_sync_event` task. The sync source is the carrier's name.
"""
from django.db import transaction
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core import sync
from apps.core.exceptions import DomainError
from apps.core.models import SyncEvent
from apps.core.permissions import HookSignaturePermission, SignatureAuthentication

from . import carriers, services


class ShippingHookView(APIView):
    authentication_classes = [SignatureAuthentication]
    permission_classes = [HookSignaturePermission]  # signed hook: the signature replaces the role check
    parser_classes = [JSONParser]  # stored as-is and parsed again when applied, so JSON only

    def verify_signature(self, request):
        return carriers.get_carrier().verify_webhook(request)

    def post(self, request):
        from apps.core.tasks import apply_sync_event

        carrier = carriers.get_carrier()
        if not isinstance(request.data, dict):
            raise DomainError("bad_payload", "Expected a JSON object", status_code=400)
        try:
            update = carrier.parse_webhook(request.data)
        except carriers.CarrierError as exc:
            raise DomainError("bad_payload", str(exc), status_code=400)
        max_len = SyncEvent._meta.get_field("external_id").max_length
        if not update.external_id or len(update.external_id) > max_len:
            raise DomainError("bad_payload", f"Event id must be 1 to {max_len} characters", status_code=400)
        event = sync.record_event(carrier.name, update.external_id, request.data)
        if event is None:
            return Response({"status": "duplicate"})
        transaction.on_commit(lambda: apply_sync_event.delay(event.pk))
        return Response({"status": "received", "event": event.pk})


def make_handler(carrier_cls):
    def apply_shipping_event(event):
        services.apply_tracking_event(carrier_cls().parse_webhook(event.payload_json))

    apply_shipping_event.__qualname__ = f"apply_shipping_event[{carrier_cls.name}]"
    return apply_shipping_event


_handlers = {}


def register_handlers():
    """One sync handler per known carrier; called from FulfilmentConfig.ready()."""
    for name, carrier_cls in carriers.CARRIERS.items():
        handler = _handlers.setdefault(name, make_handler(carrier_cls))
        sync.register(name)(handler)
