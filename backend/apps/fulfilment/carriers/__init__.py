"""Shipping aggregator clients. Services call `create_shipment()` / `get_carrier()`, never a client directly.

A new aggregator is one more CarrierClient subclass registered in CARRIERS; nothing else changes.
"""
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

from apps.core.exceptions import DomainError

from .base import CarrierClient, CarrierError, CreatedShipment, TrackingUpdate
from .fake import FakeCarrier

CARRIERS: dict[str, type[CarrierClient]] = {"fake": FakeCarrier}

__all__ = ["CarrierClient", "CarrierError", "CreatedShipment", "TrackingUpdate", "get_carrier", "create_shipment"]


def get_carrier() -> CarrierClient:
    name = getattr(settings, "SHIPPING_CARRIER", "fake") or "fake"
    try:
        return CARRIERS[name]()
    except KeyError:
        raise ImproperlyConfigured(f"Unknown SHIPPING_CARRIER {name!r}; known: {', '.join(sorted(CARRIERS))}")


def unavailable(exc) -> DomainError:
    return DomainError("carrier_unavailable", f"Shipping aggregator failed: {exc}", status_code=502)


def create_shipment(order, weight_g, dimensions_cm) -> CreatedShipment:
    """Book through the configured carrier. Any carrier failure becomes 502 carrier_unavailable."""
    try:
        return get_carrier().create_shipment(order, weight_g, dimensions_cm)
    except CarrierError as exc:
        raise unavailable(exc) from exc
