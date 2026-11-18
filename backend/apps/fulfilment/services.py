"""Shipping rules. Views call these; the shipping webhook can too."""
import logging

from django.db import transaction
from django.utils import timezone

from apps.catalog.models import Product
from apps.core import audit, storage
from apps.inventory import services as inventory
from apps.sales import services as sales
from apps.sales.models import SalesOrder

from . import carriers
from .models import Shipment

log = logging.getLogger("apps.fulfilment")


def label_key_for(order, awb) -> str:
    return f"labels/{order.order_no}/{awb}.pdf"


def ship_order(*, actor, order_id, weight_g, dimensions_cm) -> Shipment:
    """ready -> shipped: book a courier and label, then deduct stock. docs/06 "Ship an order"."""
    order = SalesOrder.objects.get(pk=order_id)
    sales._expect_status(order, SalesOrder.Status.READY)

    # 1. The carrier first, outside any transaction: if it fails, nothing has been touched (502).
    booked = carriers.create_shipment(order, weight_g, dimensions_cm)

    # 2. Everything in our database in one transaction.
    # NOT COVERED: the label booked above lives at the aggregator. If this transaction fails
    # (order changed meanwhile, DB error), the label is not undone automatically; the AWB is
    # logged at ERROR so the Owner can cancel it in the aggregator's panel.
    try:
        return _record_shipment(actor, order_id, booked, weight_g, dimensions_cm)
    except Exception:
        log.error(
            "Shipment booked but not recorded: cancel AWB %s (%s) for order %s by hand",
            booked.awb, booked.carrier, order.order_no,
        )
        raise


@transaction.atomic
def _record_shipment(actor, order_id, booked, weight_g, dimensions_cm) -> Shipment:
    order = sales._lock_order(order_id)
    sales._expect_status(order, SalesOrder.Status.READY)  # someone may have cancelled or shipped it meanwhile

    label_key = ""
    if booked.label_bytes:
        label_key = storage.put_bytes(label_key_for(order, booked.awb), booked.label_bytes, "application/pdf")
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
