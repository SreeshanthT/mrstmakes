"""Shipping rules. Views call these; the shipping webhook can too."""
import logging
from decimal import Decimal
from datetime import timezone as dt_timezone
import re
import urllib.request

from django.db import IntegrityError, transaction
from django.db.models import IntegerField, Max
from django.db.models.functions import Cast, Substr
from django.utils import timezone

from apps.catalog.models import Product
from apps.core import audit, storage
from apps.core.exceptions import DomainError
from apps.inventory import services as inventory
from apps.production.services import cost_per_good_unit
from apps.production.services import money as production_money
from apps.inventory.models import StockLot, StockMovement
from apps.sales import services as sales
from apps.sales.models import SalesOrder

from . import carriers
from .models import LithophaneUnit, Shipment, ShipmentEvent

log = logging.getLogger("apps.fulfilment")
LABEL_DOWNLOAD_TIMEOUT = 15  # seconds


def unit_item_cost(order_item):
    """Cost of a made-to-order item: the average cost per good unit of the batches that printed its units.

    Only the batch that printed the unit that passed counts; an earlier failed print of it is carried by its
    own batch (docs/05).
    """
    units = [
        *order_item.lithophane_units.filter(status=LithophaneUnit.Status.QC_DONE).select_related("batch")
        .prefetch_related("batch__runs"),  # batch_cost sums the runs
        *order_item.honeycomb_units.filter(status="done").select_related("batch").prefetch_related("batch__runs"),
    ]
    costs = [c for c in (cost_per_good_unit(u.batch) for u in units if u.batch_id) if c is not None]
    if not costs:
        return None
    return production_money(sum(costs, Decimal("0")) / len(costs))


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
    except Exception as exc:
        log.error(
            "Shipment booked but not recorded: cancel AWB %s (%s) for order %s by hand",
            booked.awb, booked.carrier, order.order_no,
        )
        if isinstance(exc, DomainError) and exc.code == "carrier_unavailable":
            # booked, then the label failed: a blind retry would book a second AWB (#351)
            raise DomainError(
                "label_unavailable",
                f"AWB {booked.awb} ({booked.carrier}) was booked but its label could not be saved. Cancel it in "
                "the courier's panel, then ship again.",
                {"awb": booked.awb, "carrier": booked.carrier}, status_code=502,
            ) from exc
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
        if item.product.tracking_level == Product.Tracking.BATCH:
            item.unit_cost = inventory.ship_out(actor=actor, order_item=item)
        else:
            item.unit_cost = unit_item_cost(item)  # made to order: no stock to deduct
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


# ---- returns and restock ----------------------------------------------------------------

RETURNABLE_ORDER = (SalesOrder.Status.SHIPPED, SalesOrder.Status.DELIVERED)


@transaction.atomic
def return_shipment(*, actor, shipment_id, reason="") -> Shipment:
    """A parcel comes back. Not yet delivered: the shipment becomes `rto`. Delivered: a customer
    return, the shipment stays `delivered`. Lost parcels cannot come back. The order becomes `returned`."""
    shipment = Shipment.objects.select_for_update().get(pk=shipment_id)
    if shipment.status == S.LOST:
        raise DomainError("wrong_status", "A lost shipment cannot be returned", {"status": shipment.status})
    order = sales._lock_order(shipment.order_id)
    sales._expect_status(order, *RETURNABLE_ORDER)
    before = shipment.status
    if shipment.status not in (S.DELIVERED, S.RTO):
        shipment.status = S.RTO
        shipment.save(update_fields=["status", "updated_at"])
    # One audit row per return, whatever happened to the shipment status, so the reason is kept.
    audit.log(actor, "update", "fulfilment_shipment", shipment.pk, {"status": before},
              {"status": shipment.status, "returned": True,
               "kind": "customer_return" if before == S.DELIVERED else "rto", "reason": reason})
    sales._set_status(actor, order, SalesOrder.Status.RETURNED)
    return shipment


def _per_lot(order_item, movement_type) -> dict:
    rows = (StockMovement.objects.filter(order_item=order_item, movement_type=movement_type)
            .values_list("lot_id", "qty"))
    totals: dict = {}
    for lot_id, qty in rows:
        totals[lot_id] = totals.get(lot_id, 0) + qty
    return totals


def restockable(order_item) -> dict:
    """Units that may still go back, per lot they shipped from (lowest lot id first): shipped out minus
    already returned."""
    shipped, returned = _per_lot(order_item, "ship_out"), _per_lot(order_item, "return_in")
    return {lot_id: qty - returned.get(lot_id, 0) for lot_id, qty in sorted(shipped.items())
            if qty - returned.get(lot_id, 0) > 0}


def line_counts(order) -> dict:
    """Per order line: units shipped out of stock and units that may still be restocked (shipped minus returned,
    per lot), read in one query for the whole order (#351). Order-level: an order ships once."""
    from django.db.models import Sum

    rows = (StockMovement.objects.filter(order_item__order=order, movement_type__in=["ship_out", "return_in"])
            .values("order_item_id", "lot_id", "movement_type").annotate(total=Sum("qty")))
    per: dict = {}
    for r in rows:
        lot = per.setdefault(r["order_item_id"], {}).setdefault(r["lot_id"], {"ship_out": 0, "return_in": 0})
        lot[r["movement_type"]] += r["total"]
    return {item_id: (sum(v["ship_out"] for v in lots.values()),
                      sum(max(v["ship_out"] - v["return_in"], 0) for v in lots.values()))
            for item_id, lots in per.items()}


@transaction.atomic
def restock_items(*, actor, shipment_id, items) -> Shipment:
    """After inspection, good returned units go back into the lots they shipped from (lowest lot id
    first, each capped at what shipped from it minus what already came back to it). All or nothing.

    `items`: [{"order_item": OrderItem, "qty": n, "reason": "inspected OK"}]. Damaged units are left out.
    """
    shipment = Shipment.objects.select_for_update().get(pk=shipment_id)
    order = sales._lock_order(shipment.order_id)
    sales._expect_status(order, SalesOrder.Status.RETURNED)

    if len({line["order_item"].pk for line in items}) != len(items):
        raise DomainError("duplicate_item", "Each order item can appear only once; set its qty instead",
                          status_code=400)
    plan, problems = [], []
    for line in items:
        item = line["order_item"]
        if item.order_id != order.pk:
            raise DomainError("not_in_order", f"Order item {item.pk} is not part of order {order.order_no}",
                              {"order_item": item.pk})
    for line in items:
        item, qty = line["order_item"], line["qty"]
        left = restockable(item)
        if qty > sum(left.values()):
            problems.append({"order_item": item.pk, "requested": qty, "restockable": sum(left.values())})
            continue
        for lot_id, room in left.items():
            take = min(room, qty)
            if take:
                plan.append((item, lot_id, take, line["reason"]))
                qty -= take
            if not qty:
                break
    if problems:
        raise DomainError(
            "restock_exceeds_shipped", "More units than were shipped and not yet returned",
            {"items": problems},
        )

    # Lock the lots in id order, like confirm, cancel and ship, so they cannot deadlock.
    lots = {lot.pk: lot for lot in StockLot.objects.select_for_update()
            .filter(pk__in={lot_id for _, lot_id, _, _ in plan}).order_by("id")}
    for item, lot_id, qty, reason in plan:
        inventory.return_in(actor=actor, order_item=item, lot=lots[lot_id], qty=qty, reason=reason)
    audit.log(actor, "update", "fulfilment_shipment", shipment.pk,
              after={"restocked": [{"order_item": i.pk, "lot": lot_id, "qty": q} for i, lot_id, q, _ in plan]})
    return shipment


# ---- lithophane units -------------------------------------------------------------------

UNIT_PREFIX = "LP-"


def next_unit_code() -> str:
    """LP-0001 and up: one more than the highest code so far (re-read on every retry, so no gaps)."""
    highest = (
        LithophaneUnit.objects.filter(unit_code__regex=r"^LP-[0-9]+$")
        .annotate(n=Cast(Substr("unit_code", len(UNIT_PREFIX) + 1), IntegerField()))
        .aggregate(m=Max("n"))["m"]
    )
    return f"{UNIT_PREFIX}{(highest or 0) + 1:04d}"


@transaction.atomic
def create_lithophane_units(*, actor, order_item, retries=5) -> list[LithophaneUnit]:
    """One unit per qty, each with a unique code (retried on a clash). A WhatsApp item's units wait for
    their photo (`awaiting_photo`); a website item's (`store_quote` set) come from its quote, already
    `approved`: the customer approved the 3D preview and paid (docs/04 "Web lithophane order")."""
    quote = order_item.store_quote
    units = []
    for _ in range(order_item.qty):
        for _attempt in range(retries):
            try:
                with transaction.atomic():  # savepoint: a clash rolls back only this attempt
                    unit = LithophaneUnit.objects.create(order_item=order_item, unit_code=next_unit_code())
                break
            except IntegrityError:
                continue  # another order took this code meanwhile
        else:
            raise DomainError("unit_code_unavailable", "Could not issue a lithophane unit code, please retry")
        if quote is not None:
            _from_quote(unit, quote, order_item.order)
        units.append(unit)
    if quote is not None:
        _hand_over_quote_images(quote)
    for unit in units:
        after = {"unit_code": unit.unit_code, "order_item": order_item.pk, "status": unit.status}
        if quote is not None:
            after |= {"via": "store", "quote": str(quote.token)}
        audit.log(actor, "create", "fulfilment_lithophaneunit", unit.pk, after=after)
    return units


def _copy_image(unit, kind, key) -> str:
    """The unit's own copy of a quote image, under lithophane/<unit_code>/, so each follows one retention rule."""
    ext = key.rsplit(".", 1)[-1].lower()
    content_type = next((t for t, e in IMAGE_TYPES.items() if e == ext), "application/octet-stream")
    return storage.put_bytes(f"lithophane/{unit.unit_code}/{kind}.{ext}", storage.read_bytes(key), content_type)


def _photo_missing(quote) -> DomainError:
    return DomainError("quote_photo_missing", f"The photo of quote {quote.token} is gone; ask the customer again",
                       {"quote": str(quote.token)})


def _print_file_key(unit) -> str:
    return f"lithophane/{unit.unit_code}/{unit.unit_code}.gcode.3mf"


def _from_quote(unit, quote, order) -> None:
    if not quote.photo_key:
        raise _photo_missing(quote)
    written = []
    preview = print_file = ""
    try:
        written.append(photo := _copy_image(unit, "photo", quote.photo_key))
        if quote.preview_key:
            written.append(preview := _copy_image(unit, "preview", quote.preview_key))
        if quote.sliced_3mf_key:  # named after the unit: no quote token in its link, and staff see whose it is
            written.append(print_file := storage.put_bytes(
                _print_file_key(unit), storage.read_bytes(quote.sliced_3mf_key), "model/3mf"))
    except Exception as exc:
        for key in written:  # no row will point at them: never leave a customer's photo behind
            storage.delete(key)
        if isinstance(exc, DomainError) and exc.code == "file_not_found":
            raise _photo_missing(quote) from exc
        raise
    unit.quote = quote
    unit.params = dict(quote.params or {})
    unit.slice_profiles = dict(quote.slice_profiles or {})
    unit.size = quote.size.name
    unit.consent_at = quote.consent_at or timezone.now()
    unit.approved_at = order.paid_at or timezone.now()
    unit.status = LithophaneUnit.Status.APPROVED
    unit.photo_key, unit.preview_key, unit.print_file_key = photo, preview, print_file
    unit.save(update_fields=["quote", "params", "slice_profiles", "size", "consent_at", "approved_at", "status",
                             "photo_key", "preview_key", "print_file_key", "updated_at"])


def _hand_over_quote_images(quote) -> None:
    """The units hold the photo and preview now: the quote lets go of its own (files deleted once this commits,
    so a rollback never loses them). It keeps the model and the sliced file, which the printer needs."""
    keys = [k for k in (quote.photo_key, quote.preview_key) if k]
    quote.photo_key = quote.preview_key = ""
    quote.save(update_fields=["photo_key", "preview_key", "updated_at"])

    def delete():
        for key in keys:
            try:
                storage.delete(key)
            except Exception:  # noqa: BLE001 - tried again when the unit's photo is purged (delete_quote_files)
                alerts.exception("Owner alert: could not delete the quote image %s; it is tried again when the "
                                 "lithophane photo is deleted", key)
    transaction.on_commit(delete)


# ---- lithophane photo, preview and approval (docs/06 "Approve a lithophane") ----------------

U = LithophaneUnit.Status
IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/heic": "heic"}
ACTIVE_ORDER = (SalesOrder.Status.CONFIRMED, SalesOrder.Status.IN_PRODUCTION)


def _lock_unit(unit_id, allowed=ACTIVE_ORDER) -> LithophaneUnit:
    """Lock the unit's order, then the unit: always order before unit, like cancel and QC, so they cannot deadlock."""
    order_id = LithophaneUnit.objects.values_list("order_item__order_id", flat=True).get(pk=unit_id)
    order = sales._lock_order(order_id)
    if order.status not in allowed:
        raise DomainError(
            "order_not_active", f"Order {order.order_no} is {order.status}; its lithophanes cannot change",
            {"order_status": order.status},
        )
    unit = LithophaneUnit.objects.select_for_update(of=("self",)).select_related("order_item", "batch").get(pk=unit_id)
    unit.order_item.order = order  # the locked row
    return unit


def _expect_unit_status(unit, *allowed):
    if unit.status not in allowed:
        raise DomainError(
            "wrong_status", f"Lithophane is {unit.status}; this needs {' or '.join(allowed)}", {"status": unit.status}
        )


def _image_key(unit, kind, content_type) -> str:
    return f"lithophane/{unit.unit_code}/{kind}.{IMAGE_TYPES[content_type]}"


def _log_unit(actor, unit, before, **after):
    audit.log(actor, "update", "fulfilment_lithophaneunit", unit.pk, before, after)


def _unit_state(unit) -> dict:
    return {"status": unit.status, "photo_key": unit.photo_key, "preview_key": unit.preview_key,
            "consent_at": unit.consent_at.astimezone(dt_timezone.utc).isoformat() if unit.consent_at else None,
            "size": unit.size}


def _delete_after_commit(*keys):
    """Customer images that no key points to any more are removed, so nothing outlives the retention rule."""
    storage.delete_after_commit(*keys)


@transaction.atomic
def record_photo(*, actor, unit_id, consent_at, content_type, size="") -> tuple[LithophaneUnit, str]:
    """The customer's photo, with the time they consented to its use. Returns (unit, upload link).

    A new photo after a preview throws the preview away: the unit goes back to `awaiting_photo`.
    """
    unit = _lock_unit(unit_id)
    _expect_unit_status(unit, U.AWAITING_PHOTO, U.PREVIEW_SENT)
    before = _unit_state(unit)
    old_photo, old_preview = unit.photo_key, unit.preview_key
    unit.photo_key = _image_key(unit, "photo", content_type)
    unit.consent_at = consent_at
    if size:
        unit.size = size
    unit.preview_key = ""
    unit.status = U.AWAITING_PHOTO
    unit.save()
    # the earlier photo (if its key differs) and the discarded preview are no longer referenced
    _delete_after_commit(old_photo if old_photo != unit.photo_key else "", old_preview)
    _log_unit(actor, unit, before, **_unit_state(unit))
    return unit, storage.upload_url(unit.photo_key, content_type)


@transaction.atomic
def record_preview(*, actor, unit_id, content_type) -> tuple[LithophaneUnit, str]:
    """The preview image sent to the customer for approval. Returns (unit, upload link)."""
    unit = _lock_unit(unit_id)
    _expect_unit_status(unit, U.AWAITING_PHOTO, U.PREVIEW_SENT)
    if not unit.photo_key or not storage.exists(unit.photo_key):
        raise DomainError("photo_missing", "Upload the customer's photo before the preview")
    before = _unit_state(unit)
    old_preview = unit.preview_key
    unit.preview_key = _image_key(unit, "preview", content_type)
    unit.status = U.PREVIEW_SENT
    unit.save()
    _delete_after_commit(old_preview if old_preview != unit.preview_key else "")
    _log_unit(actor, unit, before, **_unit_state(unit))
    return unit, storage.upload_url(unit.preview_key, content_type)


@transaction.atomic
def approve_unit(*, actor, unit_id) -> LithophaneUnit:
    """The customer said OK to the preview: printing is unlocked."""
    unit = _lock_unit(unit_id)
    _expect_unit_status(unit, U.PREVIEW_SENT)
    if not unit.preview_key or not storage.exists(unit.preview_key):
        raise DomainError("preview_missing", "Upload the preview the customer approved first")
    unit.status = U.APPROVED
    unit.approved_at = timezone.now()
    unit.save()
    _log_unit(actor, unit, {"status": U.PREVIEW_SENT}, status=unit.status, approved_at=unit.approved_at.isoformat())
    from apps.production.services import auto_plan_item  # production imports fulfilment's models: import late

    auto_plan_item(unit.order_item, [unit.pk])
    return unit


@transaction.atomic
def reject_unit(*, actor, unit_id, reason) -> LithophaneUnit:
    """A unit that passed QC is found faulty: it goes back to the queue to be printed again, and its
    order (if it was ready) goes back to in_production."""
    from apps.production.models import PrintBatch

    unit = _lock_unit(unit_id, allowed=(SalesOrder.Status.IN_PRODUCTION, SalesOrder.Status.READY))
    order = unit.order_item.order
    _expect_unit_status(unit, U.QC_DONE)
    unit.status = U.REJECTED
    unit.save(update_fields=["status", "updated_at"])
    _log_unit(actor, unit, {"status": U.QC_DONE}, status=U.REJECTED, reason=reason)
    if unit.batch_id:
        # the print was counted good at QC; it is a reject after all, so its batch's cost per good unit is right
        batch = PrintBatch.objects.select_for_update().get(pk=unit.batch_id)
        if batch.qty_good:
            before = {"qty_good": batch.qty_good, "qty_rejected": batch.qty_rejected}
            batch.qty_good -= 1
            batch.qty_rejected += 1
            batch.save(update_fields=["qty_good", "qty_rejected", "updated_at"])
            audit.log(actor, "update", "production_printbatch", batch.pk, before,
                      {"qty_good": batch.qty_good, "qty_rejected": batch.qty_rejected, "late_reject": unit.unit_code})
    if order.status == SalesOrder.Status.READY:
        sales._set_status(actor, order, SalesOrder.Status.IN_PRODUCTION)
    return unit


# ---- photo retention (docs/05, photo_deleted_at) ----------------------------------------

alerts = logging.getLogger("apps.core.alerts")


def _final_at(shipment):
    """When a parcel reached rto or lost: the carrier's last event, else the recorded return (both immutable)."""
    from apps.core.models import AuditLog

    times = [e.occurred_at for e in shipment.events.all()]
    returned = (AuditLog.objects.filter(table_name="fulfilment_shipment", row_id=str(shipment.pk),
                                        after_json__returned=True)
                .order_by("occurred_at").values_list("occurred_at", flat=True).first())
    if returned:
        times.append(returned)
    return max(times) if times else shipment.updated_at


def photo_clock(order):
    """The moment the retention window starts for an order's photos, or None while it does not run yet.

    Cancelled: now. Delivered (even if returned later): the latest delivery. Never delivered and every
    parcel came back or was lost (RTO / lost, by our return action or only by the carrier webhook): when
    the last one reached that state.
    """
    if order.status == SalesOrder.Status.CANCELLED:
        return timezone.now()
    shipments = list(order.shipments.all())
    delivered = [s.delivered_at for s in shipments if s.delivered_at]
    if order.status in (SalesOrder.Status.DELIVERED, SalesOrder.Status.RETURNED) and delivered:
        return max(delivered)
    if order.status in (SalesOrder.Status.RETURNED, SalesOrder.Status.SHIPPED) and shipments and all(
        s.status in (S.RTO, S.LOST) for s in shipments
    ):
        return max(_final_at(s) for s in shipments)
    return None


def _photo_due(unit, now, window) -> bool:
    """Is this unit's customer photo due for deletion?"""
    order = unit.order_item.order
    if order.status == SalesOrder.Status.CANCELLED:
        return True
    started = photo_clock(order)
    return started is not None and started + window <= now


def _retention_window():
    """`lithophane_return_window_days` as a whole number of days. A bad value must never stop the purge
    (that would keep customer photos): alert the Owner and use the default."""
    from datetime import timedelta
    from decimal import InvalidOperation

    from apps.core.services import DEFAULTS, get_setting

    raw = get_setting("lithophane_return_window_days")
    try:
        days = Decimal(str(raw))
        if not days.is_finite() or days < 0 or days != days.to_integral_value():
            raise ValueError(raw)
    except (InvalidOperation, ValueError):
        alerts.error("Owner alert: setting lithophane_return_window_days=%r is not a whole number of days; "
                     "using the default %s", raw, DEFAULTS["lithophane_return_window_days"])
        days = Decimal(DEFAULTS["lithophane_return_window_days"])
    return timedelta(days=int(days))


def purge_lithophane_photos(now=None) -> dict:
    """Delete customer photos (and the previews made from them) once their time is up.

    Cancelled orders: right away. Otherwise `lithophane_return_window_days` after `photo_clock(order)`:
    the delivery, or for a parcel that never arrived (RTO or lost) the moment it reached that state.
    Each unit has its own transaction; a storage failure is alerted and retried the next night. Safe to
    run again.
    """
    now = now or timezone.now()
    window = _retention_window()
    candidates = (
        LithophaneUnit.objects.filter(photo_deleted_at__isnull=True)
        .exclude(photo_key="")
        .select_related("order_item__order")
        .prefetch_related("order_item__order__shipments__events")
        .order_by("id")
    )
    purged, failed = [], []
    for unit in candidates:
        if not _photo_due(unit, now, window):
            continue
        try:
            with transaction.atomic():
                locked = LithophaneUnit.objects.select_for_update().get(pk=unit.pk)
                if locked.photo_deleted_at:
                    continue  # another run got here first
                storage.delete(locked.photo_key)
                if locked.preview_key:
                    storage.delete(locked.preview_key)
                if locked.print_file_key:
                    storage.delete(locked.print_file_key)
                if locked.quote_id:  # also any copy a rolled-back confirm left under this unit code
                    for kind in ("photo", "preview"):
                        for ext in IMAGE_TYPES.values():
                            storage.delete(f"lithophane/{locked.unit_code}/{kind}.{ext}")
                    storage.delete(_print_file_key(locked))
                before = {"photo_key": locked.photo_key, "preview_key": locked.preview_key,
                          "print_file_key": locked.print_file_key}
                locked.photo_deleted_at = now
                locked.preview_key = locked.print_file_key = ""
                locked.save(update_fields=["photo_deleted_at", "preview_key", "print_file_key", "updated_at"])
                if locked.quote_id:
                    from apps.store.models import LithophaneQuote
                    from apps.store.services import delete_quote_files

                    # the quote row is the lock two purges of its units meet on, so the last one sees the others
                    quote = LithophaneQuote.objects.select_for_update().get(pk=locked.quote_id)
                    if not LithophaneUnit.objects.filter(quote_id=quote.pk, photo_deleted_at__isnull=True) \
                            .exclude(photo_key="").exists():
                        delete_quote_files(quote)  # the model is the photo in relief: it goes too
                audit.log(None, "update", "fulfilment_lithophaneunit", locked.pk, before,
                          {"photo_deleted_at": now.isoformat(), "reason": "retention"})
            purged.append(unit.unit_code)
        except Exception as exc:  # noqa: BLE001 - one bad file must not keep the other photos
            failed.append(f"{unit.unit_code}: {exc}")
    if failed:
        alerts.error("Owner alert: %d customer photo(s) could not be deleted: %s", len(failed), "; ".join(failed))
    return {"purged": len(purged), "failed": len(failed)}
