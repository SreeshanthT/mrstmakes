"""
The only place stock numbers change. Every function writes a StockMovement and updates
the lot in the same transaction, with the lot row locked.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import F, Sum

from apps.core import audit
from apps.core.exceptions import DomainError

from .models import PartStockLot, PartStockMovement, StockLot, StockMovement, StockReservation

T = StockMovement.Type


def _move(lot, movement_type, qty, actor=None, order_item=None, reason=""):
    return StockMovement.objects.create(
        lot=lot, movement_type=movement_type, qty=qty, actor=actor if getattr(actor, "pk", None) else None,
        order_item=order_item, reason=reason,
    )


@transaction.atomic
def receive_batch(*, actor, batch, qty, unit_cost, location="") -> StockLot:
    """QC-passed units become a lot."""
    lot = StockLot.objects.create(
        product=batch.product, batch=batch, on_hand=qty, location=location, unit_cost=unit_cost or 0
    )
    _move(lot, T.BATCH_IN, qty, actor)
    return lot


def available_by_product(product_ids) -> dict:
    """{product_id: on hand minus reserved} for many products in one query (read only)."""
    rows = (StockLot.objects.filter(product_id__in=list(product_ids)).values("product_id")
            .annotate(on_hand=Sum("on_hand"), reserved=Sum("reserved")))
    totals = {pid: 0 for pid in product_ids}
    for row in rows:
        totals[row["product_id"]] = (row["on_hand"] or 0) - (row["reserved"] or 0)
    return totals


def available_for(product) -> int:
    row = StockLot.objects.filter(product=product).aggregate(on_hand=Sum("on_hand"), reserved=Sum("reserved"))
    return (row["on_hand"] or 0) - (row["reserved"] or 0)


@transaction.atomic
def reserve(*, actor, order_item, qty=None) -> list[StockReservation]:
    """Reserve from the oldest lots first. All or nothing."""
    qty = qty or order_item.qty
    lots = list(
        StockLot.objects.select_for_update()
        .filter(product=order_item.product, on_hand__gt=F("reserved"))
        .order_by("created_at", "id")
    )
    plan, needed = [], qty
    for lot in lots:
        take = min(lot.available, needed)
        plan.append((lot, take))
        needed -= take
        if needed == 0:
            break
    if needed:
        raise DomainError(
            "insufficient_stock", f"Only {qty - needed} available",
            {"product_id": order_item.product_id, "requested": qty, "shortfall": needed},
        )
    made = []
    for lot, take in plan:
        lot.reserved += take
        lot.save(update_fields=["reserved", "updated_at"])
        _move(lot, T.RESERVE, take, actor, order_item)
        made.append(StockReservation.objects.create(order_item=order_item, lot=lot, qty=take))
    return made


@transaction.atomic
def release(*, actor, order_item) -> int:
    """Cancel: give back every active reservation of this item."""
    released = 0
    for res in StockReservation.objects.select_for_update().filter(
        order_item=order_item, status=StockReservation.Status.ACTIVE
    ):
        lot = StockLot.objects.select_for_update().get(pk=res.lot_id)
        lot.reserved -= res.qty
        lot.save(update_fields=["reserved", "updated_at"])
        _move(lot, T.RELEASE, res.qty, actor, order_item)
        res.status = StockReservation.Status.RELEASED
        res.save(update_fields=["status", "updated_at"])
        released += res.qty
    return released


@transaction.atomic
def ship_out(*, actor, order_item) -> Decimal:
    """Label created: reservation becomes a deduction. Returns the average unit cost shipped."""
    total_qty, total_cost = 0, Decimal("0")
    for res in StockReservation.objects.select_for_update().filter(
        order_item=order_item, status=StockReservation.Status.ACTIVE
    ):
        lot = StockLot.objects.select_for_update().get(pk=res.lot_id)
        lot.on_hand -= res.qty
        lot.reserved -= res.qty
        lot.save(update_fields=["on_hand", "reserved", "updated_at"])
        _move(lot, T.SHIP_OUT, res.qty, actor, order_item)
        res.status = StockReservation.Status.SHIPPED
        res.save(update_fields=["status", "updated_at"])
        total_qty += res.qty
        total_cost += lot.unit_cost * res.qty
    if not total_qty:
        raise DomainError("nothing_reserved", "No active reservation for this item")
    return (total_cost / total_qty).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@transaction.atomic
def return_in(*, actor, order_item, lot, qty, reason="") -> StockLot:
    """After inspection a returned unit goes back into stock."""
    lot = StockLot.objects.select_for_update().get(pk=lot.pk)
    lot.on_hand += qty
    lot.save(update_fields=["on_hand", "updated_at"])
    _move(lot, T.RETURN_IN, qty, actor, order_item, reason)
    return lot


@transaction.atomic
def adjust(*, actor, lot, qty, reason) -> StockLot:
    """Owner correction. Needs a reason and may not drop below what is reserved."""
    if not reason.strip():
        raise DomainError("reason_required", "A reason is required for a stock adjustment", {"reason": "required"})
    if qty == 0:
        raise DomainError("zero_adjustment", "Adjustment cannot be zero")
    lot = StockLot.objects.select_for_update().get(pk=lot.pk)
    if lot.on_hand + qty < lot.reserved:
        raise DomainError(
            "below_reserved", f"{lot.reserved} units are reserved; on hand cannot go below that",
            {"on_hand": lot.on_hand, "reserved": lot.reserved},
        )
    before = {"on_hand": lot.on_hand}
    lot.on_hand += qty
    lot.save(update_fields=["on_hand", "updated_at"])
    _move(lot, T.ADJUST, qty, actor, reason=reason)
    audit.log(actor, "adjust_stock", "inventory_stocklot", lot.pk, before, {"on_hand": lot.on_hand, "reason": reason})
    return lot


def recompute(lot) -> dict:
    """Rebuild a lot's numbers from its movements (used by the nightly check)."""
    sums = {t: 0 for t in T.values}
    for row in lot.movements.values("movement_type").annotate(total=Sum("qty")):
        sums[row["movement_type"]] = row["total"]
    on_hand = sums["batch_in"] + sums["return_in"] + sums["adjust"] - sums["ship_out"]
    reserved = sums["reserve"] - sums["release"] - sums["ship_out"]
    return {"on_hand": on_hand, "reserved": reserved}


def recompute_part_lot(lot) -> dict:
    sums = {t: 0 for t in PartStockMovement.Type.values}
    for row in lot.movements.values("movement_type").annotate(total=Sum("qty")):
        sums[row["movement_type"]] = row["total"]
    return {"on_hand": sums["parts_in"] + sums["adjust"] - sums["parts_used"] - sums["scrap"]}


def find_mismatches() -> list[dict]:
    """Lots whose cached numbers differ from their ledger. A non-empty list should alert the Owner.

    Each lot is re-read under its row lock just before its movements are summed. Every stock write
    holds that lock while it changes the lot and adds its movement, so a write that commits during the
    scan is either fully before or fully after the comparison: no false alarm from a busy night.
    """
    bad = []
    for lot_id in StockLot.objects.order_by("id").values_list("id", flat=True):
        with transaction.atomic():
            lot = StockLot.objects.select_for_update().get(pk=lot_id)
            expected = recompute(lot)
        cached = {"on_hand": lot.on_hand, "reserved": lot.reserved}
        if expected != cached:
            bad.append({"lot_id": lot.pk, "cached": cached, "ledger": expected})
    for lot_id in PartStockLot.objects.order_by("id").values_list("id", flat=True):  # parts stock (P1.8)
        with transaction.atomic():
            lot = PartStockLot.objects.select_for_update().get(pk=lot_id)
            expected = recompute_part_lot(lot)
        cached = {"on_hand": lot.on_hand}
        if expected != cached:
            bad.append({"part_lot_id": lot.pk, "cached": cached, "ledger": expected})
    return bad


LEDGER_CHECK_KEY = "ledger_check_last"  # a system setting row: not in DEFAULTS, so not Owner-editable


def run_ledger_check() -> list[dict]:
    """The nightly check (docs/05): rebuild every lot from its movements, keep the result for the
    dashboard, and alert the Owner when any cached figure differs."""
    import json
    import logging

    from django.utils import timezone

    from apps.core.models import Setting

    mismatches = find_mismatches()
    result = {"at": timezone.now().isoformat(), "count": len(mismatches),
              "lots": [m["lot_id"] for m in mismatches if "lot_id" in m],
              "part_lots": [m["part_lot_id"] for m in mismatches if "part_lot_id" in m]}
    Setting.objects.update_or_create(key=LEDGER_CHECK_KEY, defaults={"value": json.dumps(result)})
    if mismatches:
        logging.getLogger("apps.core.alerts").error(
            "Owner alert: stock ledger mismatch in %d lot(s): %s", len(mismatches),
            "; ".join(f"{'lot ' + str(m['lot_id']) if 'lot_id' in m else 'part lot ' + str(m['part_lot_id'])} "
                      f"cached {m['cached']} ledger {m['ledger']}" for m in mismatches),
        )
    return mismatches


def last_ledger_check() -> dict | None:
    import json

    from apps.core.models import Setting

    row = Setting.objects.filter(key=LEDGER_CHECK_KEY).first()
    if row is None:
        return None
    try:
        data = json.loads(row.value)
    except ValueError:
        return None
    if not isinstance(data, dict):  # e.g. edited by hand in the admin
        return None
    return {"at": data.get("at"), "count": data.get("count", 0), "mismatch": bool(data.get("count"))}



# --- parts stock (docs/05 part_stock_lot, P1.8) -----------------------------------------------------
PT = PartStockMovement.Type


def _part_move(lot, movement_type, qty, actor=None, batch=None, reason=""):
    return PartStockMovement.objects.create(lot=lot, movement_type=movement_type, qty=qty, batch=batch, reason=reason,
                                            actor=actor if getattr(actor, "pk", None) else None)


@transaction.atomic
def receive_parts(*, actor, part, batch, qty, unit_cost) -> PartStockLot:
    """Good parts left over at a batch's close, at their own cost."""
    if qty <= 0:
        raise DomainError("qty_required", "Receive at least one part", status_code=400)
    if Decimal(unit_cost or 0) < 0:
        raise DomainError("bad_cost", "A part cost cannot be negative", {"unit_cost": str(unit_cost)}, status_code=400)
    lot = PartStockLot.objects.create(part=part, batch=batch, on_hand=qty, unit_cost=unit_cost or 0)
    _part_move(lot, PT.PARTS_IN, qty, actor, batch=batch)
    audit.log(actor, "create", "inventory_partstocklot", lot.pk, None,
              {"part": part.pk, "qty": qty, "batch": getattr(batch, "batch_no", None)})
    return lot


def lock_parts(parts) -> None:
    """Lock the parts lots of these parts, in part id order (the order use_parts takes them in)."""
    ids = sorted({p.pk for p in parts})
    if ids:
        list(PartStockLot.objects.select_for_update().filter(part_id__in=ids).order_by("part_id", "created_at", "id"))


def parts_available(part) -> int:
    return PartStockLot.objects.filter(part=part).aggregate(n=Sum("on_hand"))["n"] or 0


@transaction.atomic
def use_parts(*, actor, part, qty, batch) -> list[tuple]:
    """Take parts for another batch's close, oldest lot first, all or nothing.
    Returns [(lot, qty taken, unit_cost)] so the product's cost can include them. Callers taking several
    parts lock them in part id order."""
    if qty == 0:
        return []
    if qty < 0:
        raise DomainError("qty_required", "Use a positive number of parts", status_code=400)
    lots = list(PartStockLot.objects.select_for_update().filter(part=part, on_hand__gt=0).order_by("created_at", "id"))
    have = sum(lot.on_hand for lot in lots)
    if qty > have:
        raise DomainError("not_enough_parts", f"Only {have} {part.name} in parts stock", {"part": part.pk,
                          "available": have, "wanted": qty})
    taken, left = [], qty
    for lot in lots:
        if left == 0:
            break
        n = min(left, lot.on_hand)
        before = {"on_hand": lot.on_hand}
        lot.on_hand -= n
        lot.save(update_fields=["on_hand", "updated_at"])
        _part_move(lot, PT.PARTS_USED, n, actor, batch=batch)
        audit.log(actor, "adjust_stock", "inventory_partstocklot", lot.pk, before,
                  {"on_hand": lot.on_hand, "used": n, "used_for": getattr(batch, "batch_no", None)})
        taken.append((lot, n, lot.unit_cost))
        left -= n
    return taken


def _reason(reason):
    if not (reason or "").strip():
        raise DomainError("reason_required", "A reason is required", {"reason": ["This field is required."]},
                          status_code=400)
    return reason.strip()


@transaction.atomic
def scrap_parts(*, actor, lot, qty, reason) -> PartStockLot:
    """Damaged parts out of stock. Their cost counts as waste on the day (docs/05)."""
    reason = _reason(reason)
    if qty <= 0:
        raise DomainError("qty_required", "Scrap at least one part", status_code=400)
    lot = PartStockLot.objects.select_for_update().get(pk=lot.pk)
    if qty > lot.on_hand:
        raise DomainError("not_enough_parts", f"The lot has only {lot.on_hand}", {"on_hand": lot.on_hand})
    before = {"on_hand": lot.on_hand}
    lot.on_hand -= qty
    lot.save(update_fields=["on_hand", "updated_at"])
    _part_move(lot, PT.SCRAP, qty, actor, reason=reason)
    audit.log(actor, "adjust_stock", "inventory_partstocklot", lot.pk, before,
              {"on_hand": lot.on_hand, "scrapped": qty, "reason": reason})
    return lot


@transaction.atomic
def adjust_parts(*, actor, lot, qty, reason) -> PartStockLot:
    """A count correction, with a reason; never below 0."""
    reason = _reason(reason)
    if qty == 0:
        raise DomainError("zero_adjustment", "Adjustment cannot be zero", status_code=400)
    lot = PartStockLot.objects.select_for_update().get(pk=lot.pk)
    if lot.on_hand + qty < 0:
        raise DomainError("not_enough_parts", f"The lot has only {lot.on_hand}", {"on_hand": lot.on_hand})
    before = {"on_hand": lot.on_hand}
    lot.on_hand += qty
    lot.save(update_fields=["on_hand", "updated_at"])
    _part_move(lot, PT.ADJUST, qty, actor, reason=reason)
    audit.log(actor, "adjust_stock", "inventory_partstocklot", lot.pk, before, {"on_hand": lot.on_hand, "reason": reason})
    return lot
