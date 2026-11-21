"""Shipping rules. Views call these; the shipping webhook can too."""
import logging
import re
import urllib.request

from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Product
from apps.core import audit, storage
from apps.inventory import services as inventory
from apps.sales import services as sales
from apps.sales.models import SalesOrder

from . import carriers
from .models import Shipment, ShipmentEvent

log = logging.getLogger("apps.fulfilment")
LABEL_DOWNLOAD_TIMEOUT = 15  # seconds


def label_key_for(order, awb) -> str:
    safe_awb = re.sub(r"[^A-Za-z0-9._-]", "_", awb) or "label"
    return f"labels/{order.order_no}/{safe_awb}.pdf"


def _label_bytes(booked) -> bytes:
    """The label itself, downloading it when the aggregator only gives a link."""
    if booked.label_bytes:
        return booked.label_bytes
    if not booked.label_url:
        raise carriers.unavailable(f"no label returned for AWB {booked.awb}")
    try:
        with urllib.request.urlopen(booked.label_url, timeout=LABEL_DOWNLOAD_TIMEOUT) as response:  # noqa: S310
            data = response.read()
    except OSError as exc:  # URLError, HTTPError and timeouts are all OSErrors
        raise carriers.unavailable(f"could not download the label for AWB {booked.awb}: {exc}") from exc
    if not data:
        raise carriers.unavailable(f"empty label for AWB {booked.awb}")
    return data


@transaction.atomic
def ship_order(*, actor, order_id, weight_g, dimensions_cm) -> Shipment:
    """ready -> shipped: book a courier and label, then deduct stock. docs/06 "Ship an order".

    The order row stays locked while the aggregator is called, so two ship requests for one
    order cannot both book a label: the second waits, then sees `shipped` and gets 409.
    A carrier failure (502) raises before anything is written, so the rollback leaves no trace.

    NOT COVERED by the transaction: the label booked at the aggregator. Every booking is logged
    ("booked AWB ...") before it is recorded and again on commit ("recorded AWB ..."); a booked
    AWB without a recorded line was rolled back and must be cancelled by hand in the aggregator's panel.
    """
    order = sales._lock_order(order_id)
    sales._expect_status(order, SalesOrder.Status.READY)

    booked = carriers.create_shipment(order, weight_g, dimensions_cm)
    log.warning("booked AWB %s (%s) for order %s", booked.awb, booked.carrier, order.order_no)
    try:
        shipment = _record_shipment(actor, order, booked, weight_g, dimensions_cm)
    except Exception:
        log.error(
            "Shipment booked but not recorded: cancel AWB %s (%s) for order %s by hand",
            booked.awb, booked.carrier, order.order_no,
        )
        raise
    transaction.on_commit(
        lambda: log.info("recorded AWB %s for order %s as shipment %s", booked.awb, order.order_no, shipment.pk)
    )
    return shipment


def _record_shipment(actor, order, booked, weight_g, dimensions_cm) -> Shipment:
    sales.lock_order_lots(order)  # lots in id order, like confirm and cancel, so they cannot deadlock
    label_key = storage.put_bytes(label_key_for(order, booked.awb), _label_bytes(booked), "application/pdf")
    shipment = Shipment.objects.create(
        order=order, carrier=booked.carrier, awb=booked.awb, label_key=label_key, shipped_at=timezone.now(),
    )
    for item in order.items.select_related("product"):
        if item.product.tracking_level != Product.Tracking.BATCH:
            continue  # made-to-order units ship without stock (lithophane issue)
        item.unit_cost = inventory.ship_out(actor=actor, order_item=item)
        item.save(update_fields=["unit_cost", "updated_at"])

    sales._set_status(actor, order, SalesOrder.Status.SHIPPED)
    audit.log(
        actor, "create", "fulfilment_shipment", shipment.pk,
        after={"order_no": order.order_no, "awb": shipment.awb, "carrier": shipment.carrier,
               "weight_g": str(weight_g), "dimensions_cm": [str(d) for d in dimensions_cm]},
    )
    return shipment


# ---- tracking (shipping webhook) --------------------------------------------------------

S = Shipment.Status
STATUS_RANK = {S.CREATED: 0, S.PICKED_UP: 1, S.IN_TRANSIT: 2, S.DELIVERED: 3, S.RTO: 3, S.LOST: 3}
FINAL = {S.DELIVERED, S.RTO, S.LOST}


class UnknownShipment(Exception):
    """Tracking for an AWB we never created. The sync event fails and is retried nightly."""


@transaction.atomic
def apply_tracking_event(update) -> ShipmentEvent:
    """Record one carrier tracking update and move shipment (and order) status forward.

    Statuses only move forward: a late "in transit" after delivery is kept as an event but does
    not change the shipment. `delivered`, `rto` and `lost` are final.
    """
    shipment = Shipment.objects.select_for_update().filter(awb=update.awb).first()
    if shipment is None:
        raise UnknownShipment(f"No shipment with AWB {update.awb}")
    event = ShipmentEvent.objects.create(
        shipment=shipment, status=update.raw_status[:40], location=update.location,
        occurred_at=update.occurred_at, raw_json=update.raw,
    )
    new = update.status
    if new is None or shipment.status in FINAL or STATUS_RANK[new] <= STATUS_RANK[shipment.status]:
        return event

    before = shipment.status
    shipment.status = new
    fields = ["status", "updated_at"]
    if new == S.DELIVERED:
        shipment.delivered_at = update.occurred_at
        fields.append("delivered_at")
    shipment.save(update_fields=fields)
    audit.log(None, "update", "fulfilment_shipment", shipment.pk, {"status": before}, {"status": new})

    if new == S.DELIVERED:
        order = sales._lock_order(shipment.order_id)
        if order.status == SalesOrder.Status.SHIPPED:
            sales._set_status(None, order, SalesOrder.Status.DELIVERED)
    return event
