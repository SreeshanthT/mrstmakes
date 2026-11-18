"""A deterministic carrier for development and tests. No network, no account.

Set SHIPPING_FAKE_FAIL=1 (or override_settings) to make every create_shipment fail.
"""
import hashlib
import hmac
import json
import re

from django.conf import settings
from django.utils.dateparse import parse_datetime

from apps.fulfilment.models import Shipment

from .base import CarrierClient, CarrierError, CreatedShipment, TrackingUpdate

SIGNATURE_HEADER = "X-Fake-Signature"
S = Shipment.Status


def _secret() -> bytes:
    return (getattr(settings, "SHIPPING_WEBHOOK_SECRET", "") or "dev-webhook-secret").encode()


def sign(body: bytes) -> str:
    return hmac.new(_secret(), body, hashlib.sha256).hexdigest()


class FakeCarrier(CarrierClient):
    name = "fake"
    STATUS_MAP = {
        "PICKED UP": S.PICKED_UP,
        "IN TRANSIT": S.IN_TRANSIT,
        "OUT FOR DELIVERY": S.IN_TRANSIT,
        "DELIVERED": S.DELIVERED,
        "RTO INITIATED": S.RTO,
        "RTO DELIVERED": S.RTO,
        "LOST": S.LOST,
    }

    def create_shipment(self, order, weight_g, dimensions_cm) -> CreatedShipment:
        if getattr(settings, "SHIPPING_FAKE_FAIL", False):
            raise CarrierError("Fake carrier is switched to fail")
        if not weight_g or weight_g <= 0:
            raise CarrierError("Weight must be positive")
        # Deterministic and unique: the order number's digits plus how many shipments it had before.
        digits = re.sub(r"\D", "", order.order_no) or str(order.pk)
        n = Shipment.objects.filter(order=order).count() + 1
        awb = f"FAKE{digits}{n:02d}"
        label = f"%PDF-1.4 fake label {awb} {weight_g}g {dimensions_cm}".encode()
        return CreatedShipment(carrier="Fake Express", awb=awb, label_bytes=label)

    def verify_webhook(self, request) -> bool:
        given = request.headers.get(SIGNATURE_HEADER, "")
        return bool(given) and hmac.compare_digest(given, sign(request.body))

    def parse_webhook(self, payload: dict) -> TrackingUpdate:
        try:
            occurred_at = parse_datetime(payload["time"])
            if occurred_at is None:
                raise ValueError("bad time")
            raw = str(payload["status"])
            return TrackingUpdate(
                external_id=str(payload["id"]),
                awb=str(payload["awb"]),
                status=self.map_status(raw),
                raw_status=raw,
                location=str(payload.get("location", ""))[:120],
                occurred_at=occurred_at,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise CarrierError(f"Malformed webhook payload: {exc}") from exc

    # helpers for tests and local tries
    @staticmethod
    def webhook_body(event_id, awb, status, time, location="") -> bytes:
        return json.dumps({"id": event_id, "awb": awb, "status": status, "time": time, "location": location}).encode()
