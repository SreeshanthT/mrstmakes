"""The one small interface every shipping aggregator client implements (docs/06-api-design.md)."""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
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
    occurred_at: datetime  # always timezone-aware
    raw: dict = field(default_factory=dict, compare=False)  # payload as received, for shipment_event.raw_json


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
        return self.STATUS_MAP.get((raw_status or "").strip().upper())

    @classmethod
    def check_status_map(cls) -> list[str]:
        """Problems in STATUS_MAP (keys upper-case and trimmed; values Shipment.Status). Tested for every client."""
        problems = [f"{k!r} -> {v!r} is not a shipment status" for k, v in cls.STATUS_MAP.items()
                    if v not in Shipment.Status.values]
        problems += [f"key {k!r} must be upper-case and trimmed" for k in cls.STATUS_MAP if k != k.strip().upper()]
        return problems
