"""The one small interface every shipping aggregator client implements (docs/06-api-design.md)."""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime

from apps.fulfilment.models import Shipment


class CarrierError(Exception):
    """The aggregator could not be reached or refused the call. Callers see 502 carrier_unavailable."""


@dataclass(frozen=True)
class CreatedShipment:
    carrier: str  # courier chosen by the aggregator, e.g. "Delhivery"
    awb: str
    label_bytes: bytes | None = None  # either the label itself ...
    label_url: str = ""  # ... or a link to fetch it from


@dataclass(frozen=True)
class TrackingUpdate:
    external_id: str  # the aggregator's event id, for de-duplication in sync_event
    awb: str
    status: str | None  # a Shipment.Status value, or None when the raw status is not mapped
    raw_status: str
    location: str
    occurred_at: datetime


class CarrierClient(ABC):
    name = ""
    # Aggregator status text (compared upper-case, trimmed) -> Shipment.Status.
    STATUS_MAP: dict[str, str] = {}

    @abstractmethod
    def create_shipment(self, order, weight_g, dimensions_cm) -> CreatedShipment:
        """Book a courier and a label for `order`. Raise CarrierError on any failure."""

    @abstractmethod
    def verify_webhook(self, request) -> bool:
        """True when the inbound webhook request really comes from the aggregator."""

    @abstractmethod
    def parse_webhook(self, payload: dict) -> TrackingUpdate:
        """Turn a verified webhook payload into a TrackingUpdate. Raise CarrierError if it is malformed."""

    def map_status(self, raw_status: str) -> str | None:
        status = self.STATUS_MAP.get((raw_status or "").strip().upper())
        assert status is None or status in Shipment.Status.values, status
        return status
