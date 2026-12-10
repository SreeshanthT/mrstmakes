"""All production rules. Views call these; Celery tasks and webhooks can too."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db import IntegrityError, transaction
from django.db.models import Max, Min
from django.utils import timezone

from apps.catalog.models import FilamentSpool, Printer, ProductPart
from apps.core import audit, tariff
from apps.core.exceptions import DomainError
from apps.inventory import services as inventory

from .models import (
    PrintBatch, PrinterAssignment, PrinterLiveStatus, PrintRun, PrintRunLine, PrintRunSpoolUsage,
)

TWO = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value).quantize(TWO, rounding=ROUND_HALF_UP)


BATCH_NO_RETRIES = 5


def next_batch_no() -> str:
    """MSM-YYYYMMDD-NN: NN is one more than the highest number that day (docs/05). Older batches planned on
    one printer were numbered MSM-YYYYMMDD-P<printer id>-NN; their `P1-01` never counts here."""
    today = timezone.localdate()
    prefix = f"MSM-{today:%Y%m%d}-"
    used = [int(no[len(prefix):]) for no in PrintBatch.objects.filter(batch_no__startswith=prefix)
            .values_list("batch_no", flat=True) if no[len(prefix):].isdigit()]
    return f"{prefix}{max(used, default=0) + 1:02d}"


def _expect_status(batch, *allowed):
    if batch.status not in allowed:
        raise DomainError(
            "wrong_status",
            f"Batch is {batch.status}; this needs {' or '.join(allowed)}",
            {"status": batch.status},
        )


def _lock(batch_id) -> PrintBatch:
    try:
        return PrintBatch.objects.select_for_update(of=("self",)).select_related("product").get(pk=batch_id)
    except (PrintBatch.DoesNotExist, ValueError, TypeError):
        raise DomainError("not_found", "No such batch", status_code=404) from None


OPEN_BATCH = (PrintBatch.Status.PLANNED, PrintBatch.Status.IN_PROGRESS)
PLANNABLE_UNIT = ("approved", "rejected")  # rejected units go onto a new plate to be reprinted
ACTIVE_ORDER = ("confirmed", "in_production")


@dataclass(frozen=True)
class UnitKind:
    """How the units of a made-to-order product go through a batch: lithophane units (fulfilment) or honeycomb
    units (honeycomb). Production picks the kind from the product's category (docs/04 "Plan, assign, print")."""

    field: str  # the batch's related name, and the field the API takes the unit ids in
    label: str
    plannable: tuple  # the statuses a new batch takes
    queued: str  # back in the queue: a cancelled batch or run
    good: str  # passed unit QC
    rejected: str  # failed unit QC: to be printed again

    def model(self):
        if self.field == "honeycomb_units":
            from apps.honeycomb.models import HoneycombUnit
            return HoneycombUnit
        from apps.fulfilment.models import LithophaneUnit
        return LithophaneUnit

    def units(self, batch):
        return getattr(batch, self.field)


LITHOPHANE = UnitKind("lithophane_units", "lithophane", PLANNABLE_UNIT, "approved", "qc_done", "rejected")
HONEYCOMB = UnitKind("honeycomb_units", "honeycomb", ("built",), "built", "done", "built")


def unit_kind(product) -> UnitKind:
    return HONEYCOMB if product.category == "honeycomb" else LITHOPHANE


def batch_units(batch):
    """The batch's units of either kind (an empty queryset for a stock product)."""
    return unit_kind(batch.product).units(batch)


def _plate_units(batch, run) -> int:
    """How many units a finished plate of a made-to-order batch counts. A lithophane is one plate: every plate
    holds the batch's units. A honeycomb piece spans several plates (one per part), so each piece counts once:
    on the first plate that did not fail; later plates of the same pieces count none (their cost still counts)."""
    from django.db.models import F, Sum

    units = batch_units(batch).count()
    if unit_kind(batch.product) is not HONEYCOMB:
        return units
    counted = (PrintRunLine.objects.filter(run__batch=batch, run__status__in=COUNTED_RUN, implicit=True)
               .exclude(run=run).exclude(run__outcome__in=BAD_END)
               .aggregate(n=Sum(F("qty_printed") - F("qty_skipped")))["n"] or 0)
    return max(0, units - counted)


def plannable_units(product_id, kind: UnitKind = LITHOPHANE):
    """Units that plan_batch would accept for this product (the same rules as _check_units), for the plan
    screen's picker. Read-only; plan_batch still checks each unit under a lock."""
    return (
        kind.model().objects.filter(
            status__in=kind.plannable,
            order_item__product_id=product_id,
            order_item__product__active=True,  # plan_batch refuses an inactive product
            order_item__order__status__in=ACTIVE_ORDER,
        )
        .exclude(batch__status__in=OPEN_BATCH)
    )


def _check_units(product, unit_ids, kind: UnitKind = LITHOPHANE):
    """Lock and check the units for a new batch. Returns them in id order."""
    units = list(
        kind.model().objects.select_for_update(of=("self",))  # batch is nullable: lock only the units
        .select_related("order_item__order", "batch")
        .filter(pk__in=unit_ids)
        .order_by("id")
    )
    missing = sorted(set(unit_ids) - {u.pk for u in units})
    if missing:
        raise DomainError("unit_not_found", f"Unknown {kind.label} unit", {kind.field: missing}, status_code=400)
    for unit in units:
        if unit.status not in kind.plannable and kind is HONEYCOMB:
            raise DomainError("unit_not_ready", f"{unit.unit_code} is {unit.status}; only built units can be "
                              "planned", {"unit": unit.unit_code, "status": unit.status})
        if unit.status not in kind.plannable:
            raise DomainError(
                "lithophane_not_approved", f"{unit.unit_code} is {unit.status}; only approved (or rejected, to "
                "reprint) units can be planned", {"unit": unit.unit_code, "status": unit.status},
            )
        if unit.order_item.product_id != product.pk:
            raise DomainError("unit_product_mismatch", f"{unit.unit_code} is not a {product.sku}",
                              {"unit": unit.unit_code})
        if unit.order_item.order.status not in ACTIVE_ORDER:
            raise DomainError("order_not_active", f"The order of {unit.unit_code} is {unit.order_item.order.status}",
                              {"unit": unit.unit_code})
        if unit.batch_id and unit.batch.status in OPEN_BATCH:
            raise DomainError("unit_in_other_batch", f"{unit.unit_code} is already in batch {unit.batch.batch_no}",
                              {"unit": unit.unit_code, "batch": unit.batch.batch_no})
    return units


@transaction.atomic
def plan_batch(*, actor, product, qty_planned=None, lithophane_units=None, honeycomb_units=None) -> PrintBatch:
    """Plan a batch: a product and its target quantity, printed in runs on the printers assigned to it
    (docs/04). For a made-to-order product the batch holds the given units (approved lithophanes, or built
    honeycomb pieces), and qty_planned is their number."""
    if not product.active:
        raise DomainError("product_inactive", "This product is not active")
    units = []
    if product.tracking_level == product.Tracking.UNIT:
        kind = unit_kind(product)
        given, other = ((honeycomb_units, lithophane_units) if kind is HONEYCOMB
                        else (lithophane_units, honeycomb_units))
        if other:
            raise DomainError("units_not_allowed", f"{product.sku} is printed from {kind.label} units: list "
                              f"them in {kind.field}", status_code=400)
        if not given:
            raise DomainError("units_required", f"List the {kind.label} units on this plate",
                              {kind.field: ["This field is required."]}, status_code=400)
        if len(set(given)) != len(given):
            raise DomainError("duplicate_unit", "A unit is listed twice", status_code=400)
        units = _check_units(product, given, kind)
        if qty_planned is not None and qty_planned != len(units):
            raise DomainError("qty_mismatch", f"qty_planned must equal the {len(units)} units listed",
                              {"qty_planned": qty_planned})
        qty_planned = len(units)
    else:
        if lithophane_units or honeycomb_units:
            raise DomainError("units_not_allowed", f"{product.sku} is made in batches; it has no units",
                              status_code=400)
        if not qty_planned:
            raise DomainError("qty_required", "qty_planned is required",
                              {"qty_planned": ["This field is required."]}, status_code=400)
    if qty_planned < 1:
        raise DomainError("qty_required", "qty_planned must be at least 1", {"qty_planned": qty_planned},
                          status_code=400)
    batch = None
    for _ in range(BATCH_NO_RETRIES):
        batch_no = next_batch_no()
        try:
            with transaction.atomic():  # savepoint: a clash rolls back only this attempt
                batch = PrintBatch.objects.create(batch_no=batch_no, product=product, qty_planned=qty_planned)
            break
        except IntegrityError:
            if not PrintBatch.objects.filter(batch_no=batch_no).exists():
                raise  # some other constraint failed: not a number clash
            continue  # someone planned a batch at the same moment: read the highest again
    if batch is None:
        raise DomainError("batch_no_unavailable", "Could not issue a batch number, please retry")
    for unit in units:
        unit.batch = batch
        unit.save(update_fields=["batch", "updated_at"])
    audit.log(actor, "create", "production_printbatch", batch.pk,
              after={"batch_no": batch.batch_no, "units": [u.unit_code for u in units]})
    return batch


def _expect_open_plate(batch):
    """Units are added or taken out only while the batch is planned and nothing was printed on it."""
    _expect_status(batch, PrintBatch.Status.PLANNED)
    if batch.runs.exists():
        raise DomainError("has_runs", "Something was printed on this batch: its units cannot change",
                          {"batch": batch.batch_no})
    if batch.product.tracking_level != batch.product.Tracking.UNIT:
        raise DomainError("units_not_allowed", f"{batch.product.sku} is made in batches; it has no units",
                          status_code=400)
    if not batch.product.active:
        raise DomainError("product_inactive", "This product is not active")


@transaction.atomic
def add_units_to_batch(*, actor, batch_id, unit_ids) -> PrintBatch:
    """Put more units of the batch's product on a planned plate (docs/04 "Batches for orders"). The same
    rules as planning; qty_planned follows the units."""
    if not unit_ids:
        raise DomainError("units_required", "List the units to add", {"units": ["This field is required."]},
                          status_code=400)
    if len(set(unit_ids)) != len(unit_ids):
        raise DomainError("duplicate_unit", "A unit is listed twice", status_code=400)
    found = PrintBatch.objects.select_related("product").filter(pk=batch_id).first()
    if found is None:
        raise DomainError("not_found", "No such batch", status_code=404)
    _expect_open_plate(found)
    kind = unit_kind(found.product)
    # the units first, then the batch: the automatic planning holds a unit when it comes to its batch
    units = _check_units(found.product, unit_ids, kind)
    batch = _lock(batch_id)
    _expect_open_plate(batch)  # again under the lock
    for unit in units:
        unit.batch = batch
        unit.save(update_fields=["batch", "updated_at"])
    before = batch.qty_planned
    batch.qty_planned = kind.units(batch).count()
    batch.save(update_fields=["qty_planned", "updated_at"])
    audit.log(actor, "update", "production_printbatch", batch.pk, {"qty_planned": before},
              {"qty_planned": batch.qty_planned, "units_added": [u.unit_code for u in units]})
    return batch


@transaction.atomic
def remove_unit_from_batch(*, actor, batch_id, unit_id, cancel_if_empty=False) -> PrintBatch:
    """Take a unit off a planned plate; it waits for another batch. The last unit is taken out only by
    cancelling the batch (cancel_if_empty: an order being cancelled)."""
    # its assigned printers first, then the batch, as cancel_batch does
    list(Printer.objects.select_for_update(of=("self",)).filter(assignment__batch_id=batch_id).order_by("pk"))
    batch = _lock(batch_id)
    _expect_status(batch, PrintBatch.Status.PLANNED)
    if batch.runs.exists():
        raise DomainError("has_runs", "Something was printed on this batch: its units cannot change",
                          {"batch": batch.batch_no})
    kind = unit_kind(batch.product)
    unit = kind.units(batch).select_for_update(of=("self",)).filter(pk=unit_id).first()
    if unit is None:
        raise DomainError("unit_not_in_batch", "This unit is not on this batch", {"unit": unit_id}, status_code=400)
    left = kind.units(batch).exclude(pk=unit.pk).count()
    if not left:
        if not cancel_if_empty:
            raise DomainError("last_unit", f"{unit.unit_code} is the last unit of {batch.batch_no}: cancel the "
                              "batch instead", {"batch": batch.batch_no})
        return cancel_batch(actor=actor, batch_id=batch.pk)  # puts the unit back in the queue
    unit.batch = None
    unit.save(update_fields=["batch", "updated_at"])
    audit.log(actor, "update", "production_printbatch", batch.pk, {"qty_planned": batch.qty_planned},
              {"qty_planned": left, "unit_removed": unit.unit_code})
    batch.qty_planned = left
    batch.save(update_fields=["qty_planned", "updated_at"])
    return batch


def release_order_units(*, actor, order) -> list[str]:
    """An order being cancelled (locked by the caller) takes its units off the planned plates that printed
    nothing yet (the ones the automatic planning made, say); a plate left empty is cancelled. Units on a plate
    that printed stay, and cancel_order refuses."""
    from apps.fulfilment.models import LithophaneUnit
    from apps.honeycomb.models import HoneycombUnit

    rows = set()
    for model in (LithophaneUnit, HoneycombUnit):
        rows |= set(model.objects.filter(order_item__order=order, batch__status=PrintBatch.Status.PLANNED,
                                         batch__runs__isnull=True).values_list("batch_id", "pk", "unit_code"))
    for batch_id, unit_id, _code in sorted(rows):
        remove_unit_from_batch(actor=actor, batch_id=batch_id, unit_id=unit_id, cancel_if_empty=True)
    return sorted(code for _b, _u, code in rows)


def auto_plan_item(order_item, unit_ids=None) -> PrintBatch | None:
    """With the `production_batch_mode` setting on `auto` (the default), units of a made-to-order item go on the
    item's own planned plate (nothing printed on it yet), or on a new one (docs/04 "Batches for orders"). At order
    confirm every unit a batch may take; when a honeycomb piece is built, a lithophane approved or a unit rejected
    at QC, only that unit (`unit_ids`), so a unit staff took out stays out. Units of an inactive product or order
    are left for staff; a refusal is written to the order item's audit log and never stops the caller."""
    from apps.core.services import get_setting

    if get_setting("production_batch_mode") != "auto":
        return None
    product = order_item.product
    if product.tracking_level != product.Tracking.UNIT:
        return None
    kind = unit_kind(product)
    candidates = plannable_units(product.pk, kind).filter(order_item=order_item)
    if unit_ids is not None:
        candidates = candidates.filter(pk__in=unit_ids)
    ids = list(candidates.order_by("id").values_list("pk", flat=True))
    if not ids:
        return None
    mine = (PrintBatch.objects.filter(status=PrintBatch.Status.PLANNED, product=product, runs__isnull=True,
                                      **{f"{kind.field}__order_item": order_item})
            .order_by("id").values_list("pk", flat=True).first())
    try:
        with transaction.atomic():  # savepoint: a refusal rolls back only this
            if mine is not None:
                return add_units_to_batch(actor=None, batch_id=mine, unit_ids=ids)
            return plan_batch(actor=None, product=product, **{kind.field: ids})
    except DomainError as exc:
        audit.log(None, "update", "sales_orderitem", order_item.pk, None,
                  {"auto_batch": "skipped", "code": exc.code, "reason": exc.message})
        return None


def batch_cost(batch) -> Decimal:
    """The sum of the batch's runs, cancelled ones left out."""
    runs = [r for r in batch.runs.all() if r.status != PrintRun.Status.CANCELLED]
    return sum((r.filament_cost + r.electricity_cost + r.wear_cost for r in runs), Decimal("0"))


def cost_per_good_unit(batch) -> Decimal | None:
    """Batch cost divided by good units, so rejects are paid for by the good ones. A batch closed from
    its runs keeps the figure worked out at the close (product cost + waste per product)."""
    if batch.cost_per_good_unit is not None:
        return batch.cost_per_good_unit
    if not batch.qty_good:
        return None
    return money(batch_cost(batch) / batch.qty_good)


@transaction.atomic
def qc_batch(*, actor, batch_id, rejected_units=None) -> PrintBatch:
    """A made-to-order batch (lithophane or honeycomb) is checked unit by unit, and that closes it (docs/05):
    only units judged good count as made; no stock lot (each unit belongs to its order). Any other batch closes
    with close_batch."""
    # its assigned printers first, then the batch, as everywhere
    list(Printer.objects.select_for_update(of=("self",)).filter(assignment__batch_id=batch_id).order_by("pk"))
    batch = _lock(batch_id)
    if batch.product.tracking_level != batch.product.Tracking.UNIT:
        raise DomainError("close_required", "This batch is not checked per unit: close it instead",
                          {"batch": batch.batch_no})
    _expect_status(batch, PrintBatch.Status.IN_PROGRESS)
    _expect_runs_closed(batch, lithophane=True)
    batch = _qc_units(actor, batch, rejected_units or [])
    # the counts onto the runs' lines: a failed or stopped run is all rejected (its whole cost is waste); the
    # units judged go onto the finished runs, newest first, so the rejects are waste at their run's piece cost
    good, rejected = batch.qty_good, batch.qty_rejected
    lines = (PrintRunLine.objects.select_for_update().select_related("run")
             .filter(run__batch=batch, run__status=PrintRun.Status.PRINTED).order_by("-run_id", "id"))
    for line in lines:
        pieces = line.qty_printed - line.qty_skipped
        if line.run.outcome in BAD_END:
            line.qty_good, line.qty_rejected = 0, pieces
        else:
            line.qty_rejected = min(rejected, pieces)
            line.qty_good = min(good, pieces - line.qty_rejected)
            rejected, good = rejected - line.qty_rejected, good - line.qty_good
        line.save(update_fields=["qty_good", "qty_rejected"])
    batch.runs.filter(status=PrintRun.Status.PRINTED).update(status=PrintRun.Status.QC_DONE, updated_at=timezone.now())
    _close(batch, actor=actor, cost_per_good_unit=None)  # batch cost / good, so a late reject moves it
    kind = unit_kind(batch.product)
    rejected = list(kind.units(batch).filter(status=kind.rejected).select_related("order_item__product"))
    for item in {u.order_item_id: u.order_item for u in rejected}.values():  # the reprint goes on a new plate
        auto_plan_item(item, [u.pk for u in rejected if u.order_item_id == item.pk])
    return batch

def _qc_units(actor, batch, rejected_ids) -> PrintBatch:
    from apps.sales import services as sales

    # Orders first (in id order), then units: the same lock order as cancel_order, so they cannot deadlock.
    kind = unit_kind(batch.product)
    order_ids = sorted(set(kind.units(batch).values_list("order_item__order_id", flat=True)))
    orders = {oid: sales._lock_order(oid) for oid in order_ids}
    units = list(kind.units(batch).select_for_update(of=("self",)).select_related("order_item").order_by("id"))
    unknown = sorted(set(rejected_ids) - {u.pk for u in units})
    if unknown:
        raise DomainError("unit_not_in_batch", "These units are not on this batch",
                          {"rejected_units": unknown}, status_code=400)
    rejected = set(rejected_ids)
    for unit in units:
        unit.status = kind.rejected if unit.pk in rejected else kind.good
        unit.save(update_fields=["status", "updated_at"])
    batch.qty_rejected = len(rejected)
    batch.qty_good = len(units) - batch.qty_rejected
    batch.save()
    audit.log(
        actor, "update", "production_printbatch", batch.pk, {"status": batch.status},
        {"status": "closed", "good": [u.unit_code for u in units if u.pk not in rejected],
         "rejected": [u.unit_code for u in units if u.pk in rejected]},
    )
    for order_id in order_ids:
        sales.refresh_order_status(orders[order_id], actor)
    return batch


@transaction.atomic
def cancel_batch(*, actor, batch_id) -> PrintBatch:
    # its assigned printers first (in id order), then the batch: the bridge locks a printer and then reads
    # its assignment, so the two never cross
    list(Printer.objects.select_for_update(of=("self",)).filter(assignment__batch_id=batch_id).order_by("pk"))
    batch = _lock(batch_id)
    _expect_status(batch, PrintBatch.Status.PLANNED, PrintBatch.Status.IN_PROGRESS)
    if batch.runs.filter(status__in=LIVE_RUN).exists():
        raise DomainError("has_runs", "Something was printed on this batch: close it instead",
                          {"batch": batch.batch_no})
    before = batch.status
    batch.status = PrintBatch.Status.CANCELLED
    batch.save()
    freed = list(batch.assignments.values_list("printer__code", flat=True))
    batch.assignments.all().delete()  # a cancelled batch has no printers
    released = []
    kind = unit_kind(batch.product)
    for unit in kind.units(batch).select_for_update():  # back to the queue, ready for another plate
        unit.status, unit.batch = kind.queued, None
        unit.save(update_fields=["status", "batch", "updated_at"])
        released.append(unit.unit_code)
    audit.log(actor, "update", "production_printbatch", batch.pk, {"status": before},
              {"status": "cancelled", "units_released": released, "printers_unassigned": freed})
    return batch


# --- printers assigned to batches (docs/04 "Plan, assign, print") ----------------------------------
ASSIGNABLE = (PrintBatch.Status.PLANNED, PrintBatch.Status.IN_PROGRESS)


def _lock_printer(printer_id) -> Printer:
    try:
        return Printer.objects.select_for_update().get(pk=printer_id)
    except (Printer.DoesNotExist, ValueError, TypeError):
        raise DomainError("not_found", "No such printer", status_code=404) from None


@transaction.atomic
def assign_printer(*, actor, printer_id, batch_id, slot_spools=None) -> PrinterAssignment:
    """The printer now prints for this batch: each of its prints becomes a run of it. Moves the printer
    from the batch it worked for. Printer first, then the batch, as everywhere."""
    printer = _lock_printer(printer_id)
    batch = _lock(batch_id)
    if not printer.active or printer.status == Printer.Status.MAINTENANCE:
        raise DomainError("printer_unavailable", f"Printer {printer.code} is "
                          f"{'inactive' if not printer.active else 'in maintenance'}", {"printer": printer.code})
    if batch.status not in ASSIGNABLE:
        raise DomainError("wrong_status", f"Batch {batch.batch_no} cannot take printers ({batch.status})",
                          {"status": batch.status})
    running = PrintRun.objects.filter(printer=printer, status=PrintRun.Status.PRINTING).exclude(batch=batch).first()
    if running is not None:
        raise DomainError("printer_busy", f"Printer {printer.code} is printing for another batch",
                          {"printer": printer.code, "batch": running.batch.batch_no})
    current = PrinterAssignment.objects.filter(printer=printer).select_related("batch").first()
    before = ({"batch": current.batch.batch_no, "slot_spools": current.slot_spools} if current else None)
    if current is None:
        current = PrinterAssignment(printer=printer)
    current.batch, current.slot_spools, current.assigned_by = batch, dict(slot_spools or {}), actor
    if current.pk is not None:
        current.assigned_at = timezone.now()
    current.save()
    # keyed by the printer: a printer has one assignment, replaced when it moves, so its history is one row id
    audit.log(actor, "update" if before else "create", "production_printerassignment", printer.pk, before,
              {"batch": batch.batch_no, "slot_spools": current.slot_spools, "printer": printer.code})
    return current


@transaction.atomic
def unassign_printer(*, actor, printer_id, reason=None) -> Printer:
    """The printer works for no batch: its prints are not recorded until it is assigned again."""
    printer = _lock_printer(printer_id)
    current = PrinterAssignment.objects.filter(printer=printer).select_related("batch").first()
    if current is not None:
        audit.log(actor, "delete", "production_printerassignment", printer.pk,
                  {"batch": current.batch.batch_no, "printer": printer.code}, {"reason": reason} if reason else None)
        current.delete()
    return printer


STATUS_FIELDS = ("state", "job_name", "job_file", "progress_pct", "layer", "total_layers", "remaining_min",
                 "nozzle_temp", "bed_temp", "error_code", "estimate_minutes", "estimate_grams")


@transaction.atomic
def record_statuses(*, bridge, reports: list[dict]) -> int:
    """Store the bridge's printer reports (docs/06 "Printer bridge"). Every printer must be an active
    LAN printer, or nothing is stored. A report older than the stored one is skipped (they can arrive
    out of order after a reconnect). Returns how many reports were applied."""
    ids = {r["printer"] for r in reports}
    # lock the printers first: their status rows may not exist yet, and two posts must not both create one
    printers = {p.pk: p for p in Printer.objects.select_for_update()
                .filter(pk__in=ids, active=True, connection=Printer.Connection.BAMBU_LAN).order_by("pk")}
    unknown = sorted(ids - set(printers))
    if unknown:
        raise DomainError("validation_error", "Some printers are not connected printers",
                          {"reports": [f"Printer {i} is not an active LAN printer." for i in unknown]}, status_code=400)
    current = {s.printer_id: s for s in PrinterLiveStatus.objects.select_for_update().filter(printer_id__in=ids)}
    applied = 0
    for report in sorted(reports, key=lambda r: r["reported_at"]):
        row = current.get(report["printer"])
        if row is not None and row.reported_at >= report["reported_at"]:
            # nothing newer, but the bridge did hear from the printer: keep it shown online
            PrinterLiveStatus.objects.filter(pk=row.pk).update(received_at=timezone.now())
            continue
        values = {f: report[f] for f in STATUS_FIELDS}
        values["estimate_grams"] = {str(k): str(v) for k, v in values["estimate_grams"].items()}
        objects = report.get("objects")
        values["objects_on_plate"] = None if objects is None else [{"id": o["id"], "name": o["name"]} for o in objects]
        values["skipped_objects"] = list(dict.fromkeys(report.get("skipped_objects") or []))
        if row is None:
            row = PrinterLiveStatus(printer=printers[report["printer"]])
            current[report["printer"]] = row
        previous = ((row.state, row.progress_pct, row.job_name, row.job_file, row.reported_at) if row.pk
                    else (None, None, "", "", None))
        for name, value in values.items():
            setattr(row, name, value)
        row.reported_at = report["reported_at"]
        row.bridge = bridge
        row.save()
        if PrinterAssignment.objects.filter(printer_id=row.printer_id).exists() or \
                PrintRun.objects.filter(printer_id=row.printer_id, status=PrintRun.Status.PRINTING).exists():
            follow_runs(row, previous)  # its prints are runs of the batch it is assigned to
        applied += 1
    return applied


def live_block(status, now=None) -> dict | None:
    """The `live` block of a printer answer: the latest report and whether it is recent."""
    if status is None:
        return None
    from django.conf import settings

    now = now or timezone.now()
    online = (now - status.received_at).total_seconds() <= settings.PRINTER_ONLINE_SECONDS
    return {
        "online": online, "last_seen": status.received_at, "reported_at": status.reported_at,
        "state": status.state,  # the last state reported; check "online" before trusting it
        **{f: getattr(status, f) for f in STATUS_FIELDS if f != "state"},
        "nozzle_temp": str(status.nozzle_temp) if status.nozzle_temp is not None else None,
        "bed_temp": str(status.bed_temp) if status.bed_temp is not None else None,
        "objects": status.objects_on_plate,  # null until the bridge has read the sliced file
        "skipped_objects": status.skipped_objects,
    }


# --- printer states (docs/04 "Runs follow the printer") ---------------------------------------
JOB_RUNNING = ("preparing", "printing", "paused")
JOB_ENDED = ("finished", "failed")


def _grams_by_slot(status, fraction) -> dict[str, Decimal]:
    grams = {}
    for slot, value in (status.estimate_grams or {}).items():
        amount = (Decimal(str(value)) * fraction).quantize(TWO, rounding=ROUND_HALF_UP)
        if amount > 0:
            grams[str(slot)] = amount
    return grams


# --- print runs by hand (docs/04 "Plan, assign, print", step 3) ------------------------------------
LIVE_RUN = (PrintRun.Status.PRINTING, PrintRun.Status.NEEDS_REVIEW, PrintRun.Status.PRINTED, PrintRun.Status.QC_DONE)


def _lock_run(run_id) -> PrintRun:
    """A run, its printer and its batch locked in the bridge's order: printer, batch, run."""
    try:
        ids = PrintRun.objects.values_list("printer_id", "batch_id").get(pk=run_id)
    except (PrintRun.DoesNotExist, ValueError, TypeError):
        raise DomainError("not_found", "No such run", status_code=404) from None
    _lock_printer(ids[0])
    _lock(ids[1])
    return PrintRun.objects.select_for_update(of=("self",)).select_related("printer", "batch__product").get(pk=run_id)


@transaction.atomic
def start_run(*, actor, batch_id, printer_id, started_at=None) -> PrintRun:
    printer = _lock_printer(printer_id)
    batch = _lock(batch_id)
    return _open_run(actor=actor, batch=batch, printer=printer, started_at=started_at, via="panel")


def _open_run(*, actor, batch, printer, started_at=None, via="panel", job_name="", job_file="") -> PrintRun:
    """A new printing run of `batch` on `printer` (both locked). The same rules for the panel and the bridge."""
    if not printer.active or printer.status == Printer.Status.MAINTENANCE:
        raise DomainError("printer_unavailable", f"Printer {printer.code} is "
                          f"{'inactive' if not printer.active else 'in maintenance'}", {"printer": printer.code})
    assignment = PrinterAssignment.objects.filter(printer=printer).first()
    if assignment is None or assignment.batch_id != batch.pk:
        raise DomainError("printer_not_assigned", f"Printer {printer.code} is not assigned to {batch.batch_no}",
                          {"printer": printer.code})
    _expect_status(batch, PrintBatch.Status.PLANNED, PrintBatch.Status.IN_PROGRESS)
    if PrintRun.objects.filter(printer=printer, status=PrintRun.Status.PRINTING).exists():
        raise DomainError("printer_busy", f"Printer {printer.code} is already printing", {"printer": printer.code})
    now = timezone.now()
    started_at = started_at or now
    if started_at > now:
        raise DomainError("bad_start_time", "The start time is in the future", status_code=400)
    last_end = (PrintRun.objects.filter(printer=printer, ended_at__isnull=False).exclude(status=PrintRun.Status.CANCELLED)
                .order_by("-ended_at").values_list("ended_at", flat=True).first())
    if last_end is not None and started_at < last_end:
        raise DomainError("bad_start_time", f"Printer {printer.code} was still printing then (until {last_end:%H:%M})",
                          {"started_at": last_end.isoformat()}, status_code=400)
    in_force = tariff.tariff_at(started_at)
    if in_force is None:
        raise DomainError("no_tariff", "No electricity tariff is in force; add one in Settings")
    kind = unit_kind(batch.product)
    units = list(kind.units(batch).select_for_update(of=("self",)).select_related("order_item__order")
                 .order_by("id"))
    for unit in units:
        if kind is HONEYCOMB and unit.status not in ("built", "printing"):
            raise DomainError("unit_not_ready", f"{unit.unit_code} is {unit.status}; it cannot be printed",
                              {"unit": unit.unit_code})
        if kind is LITHOPHANE and unit.approved_at is None:
            raise DomainError("lithophane_not_approved", "Customer has not approved every lithophane in this batch",
                              {"unit": unit.unit_code})
        if unit.order_item.order.status not in ACTIVE_ORDER:
            raise DomainError("order_not_active", f"The order of {unit.unit_code} is {unit.order_item.order.status}",
                              {"unit": unit.unit_code})
    run = PrintRun.objects.create(batch=batch, printer=printer, started_at=started_at,
                                  slot_spools=assignment.slot_spools, wear_rate=printer.wear_rate_per_hour(),
                                  tariff=tariff.tariff_snapshot(in_force), job_name=job_name, job_file=job_file)
    printer.status = Printer.Status.BUSY
    printer.save(update_fields=["status", "updated_at"])
    if batch.status == PrintBatch.Status.PLANNED:
        batch.status = PrintBatch.Status.IN_PROGRESS
        batch.save(update_fields=["status", "updated_at"])
    for unit in units:
        if unit.status != "printing":
            unit.status = "printing"
            unit.save(update_fields=["status", "updated_at"])
    audit.log(actor, "create", "production_printrun", run.pk, None,
              {"batch": batch.batch_no, "printer": printer.code, "started_at": started_at.isoformat(),
               "job_name": job_name, "via": via})
    return run


def split_run_cost(run) -> None:
    """Share the run's cost between its lines by part weight x pieces printed (by pieces when no weights are
    set); rounding goes to the last line so the lines add up. A line without pieces gets nothing, and a run
    without pieces keeps its cost on the run (docs/05 "Cost snapshot")."""
    lines = list(run.lines.select_related("part").order_by("id"))
    total = money(run.filament_cost + run.electricity_cost + run.wear_cost)
    weights = {ln.pk: (ln.part.weight_g if ln.part is not None else Decimal(0)) * ln.qty_printed for ln in lines}
    if not any(weights.values()):
        weights = {ln.pk: Decimal(ln.qty_printed) for ln in lines}
    whole = sum(weights.values(), Decimal(0))
    # whole paise by the largest remainder: never negative, and the lines add up to the run cost exactly
    cents = int(total * 100) if whole else 0
    shares = {ln.pk: Decimal(cents) * weights[ln.pk] / whole if whole else Decimal(0) for ln in lines}
    given = {pk: int(share) for pk, share in shares.items()}
    left = cents - sum(given.values())
    for pk in sorted(shares, key=lambda k: (-(shares[k] - given[k]), -weights[k], k))[:left]:
        given[pk] += 1
    for ln in lines:
        ln.cost = Decimal(given[ln.pk]) / 100
        ln.unit_cost = money(ln.cost / ln.qty_printed) if ln.qty_printed else Decimal(0)
        ln.save(update_fields=["cost", "unit_cost"])


@transaction.atomic
def finish_run(*, actor, run_id, ended_at, outcome, spools, lines=None, qty=None, finished_by="manual") -> PrintRun:
    """End a printing run by hand, or confirm one in needs_review. spools: [{"spool", "grams_used"}];
    lines: [{"part": ProductPart, "qty_printed"}] for a product with parts, else qty (one implicit line).
    A waiting run whose filament the printer already gave keeps it: then no spools are sent, and its end
    time stays the printer's."""
    run = _lock_run(run_id)
    if run.status not in (PrintRun.Status.PRINTING, PrintRun.Status.NEEDS_REVIEW):
        raise DomainError("wrong_status", f"Run is {run.status}; this needs printing or needs_review",
                          {"status": run.status})
    waiting = run.status == PrintRun.Status.NEEDS_REVIEW
    if outcome not in (PrintRun.Outcome.FINISHED, PrintRun.Outcome.FAILED):
        raise DomainError("validation_error", "Some inputs are not valid", {"outcome": ["finished or failed"]},
                          status_code=400)
    if ended_at < run.started_at:
        raise DomainError("bad_end_time", "End time is before the start time")
    if ended_at > timezone.now():
        raise DomainError("bad_end_time", "End time is in the future")
    taken = waiting and run.usages.exists()
    if taken and spools:
        raise DomainError("figures_already_taken", "The printer's filament figures are recorded already; "
                          "send only the pieces", {"spools": ["Leave empty: the printer's grams are kept."]},
                          status_code=400)
    if not spools and outcome != PrintRun.Outcome.FAILED and not taken:
        raise DomainError("no_spools", "Enter the grams used for at least one spool")
    batch, product = run.batch, run.batch.product
    unresolved = run.lines.filter(part__isnull=True, implicit=False)
    keep = waiting and lines is None and qty is None and run.lines.exists() and not unresolved.exists()
    if (waiting and lines is None and qty is None and outcome == PrintRun.Outcome.FAILED
            and run.lines.filter(part__isnull=False).exists()):
        keep = True  # a failed plate: its known pieces stay (all rejected at QC); unknown names are dropped
        unresolved.delete()
    rows = [] if keep else _run_lines(product, batch, lines, qty, failed=outcome == PrintRun.Outcome.FAILED, run=run)
    skipped = {ln.part_id: ln.qty_skipped for ln in run.lines.filter(part__isnull=False)}
    for row in rows:  # the printer's skipped pieces stay with their part when the form gives the lines
        part = row.get("part")
        if part is not None and part.pk in skipped:
            row["qty_skipped"] = min(skipped[part.pk], row["qty_printed"])
    if run.printer_report.get("pending_reason"):  # confirmed by a person: no longer waiting
        run.printer_report = {k: v for k, v in run.printer_report.items() if k != "pending_reason"}
    if taken:  # the printer's figures were taken already: only the pieces were missing
        spools = []
        run.status = PrintRun.Status.PRINTED
        run.outcome, run.finished_by = outcome, finished_by
        run.save()
    else:
        _close_run(run, ended_at=ended_at, outcome=outcome, spools=spools, finished_by=finished_by)
    report = {k: v for k, v in (run.printer_report or {}).items() if k != "unknown_objects"}
    if report != run.printer_report:
        run.printer_report = report
        run.save(update_fields=["printer_report", "updated_at"])
    if not keep:
        run.lines.all().delete()
        for row in rows:
            PrintRunLine.objects.create(run=run, **row)
    split_run_cost(run)
    audit.log(actor, "update", "production_printrun", run.pk, {"status": "needs_review" if waiting else "printing"},
              {"status": "printed", "outcome": outcome, "pieces": sum(run.lines.values_list("qty_printed", flat=True)),
               "via": "panel"})
    return run


def time_costs(started_at, ended_at, watts, tariff_snapshot: dict, wear_rate) -> tuple[Decimal, Decimal]:
    """Electricity and printer wear for printing from `started_at` to `ended_at` (docs/05 "Cost snapshot").
    Shared by finished runs and store quotes, so both are costed the same way."""
    hours = Decimal((ended_at - started_at) // timedelta(microseconds=1)) / Decimal(3_600_000_000)
    electricity = money(tariff.electricity_cost(started_at, ended_at, watts, tariff_snapshot))
    return electricity, money(hours * (wear_rate or 0))


def _close_run(run, *, ended_at, outcome, spools, finished_by):
    """Deduct the spools, price the run and free its printer. Refusals (spool_too_low) leave nothing behind
    when the caller is atomic."""
    filament = Decimal(0)
    for entry in spools or []:
        spool = FilamentSpool.objects.select_for_update().get(pk=entry["spool"].pk)
        grams = Decimal(entry["grams_used"])
        if grams > spool.grams_left:
            raise DomainError("spool_too_low", f"Spool #{spool.pk} has only {spool.grams_left} g left",
                              {"spool_id": spool.pk})
        usage, created = PrintRunSpoolUsage.objects.get_or_create(run=run, spool=spool,
                                                                  defaults={"grams_used": grams})
        if not created:
            raise DomainError("duplicate_spool", f"Spool #{spool.pk} is listed twice", {"spool_id": spool.pk},
                              status_code=400)
        spool.grams_left -= grams
        spool.save(update_fields=["grams_left", "updated_at"])
        filament += grams / 1000 * spool.cost_per_kg
    run.ended_at = ended_at
    run.filament_cost = money(filament)
    run.electricity_cost, run.wear_cost = time_costs(run.started_at, ended_at, run.printer.avg_watts, run.tariff,
                                                     run.wear_rate)
    run.status, run.outcome, run.finished_by = PrintRun.Status.PRINTED, outcome, finished_by
    run.save()
    _free_printer(run)


def _run_lines(product, batch, lines, qty, failed, run=None) -> list[dict]:
    has_parts = ProductPart.objects.filter(product=product).exists()
    if has_parts and not ProductPart.objects.filter(product=product, active=True).exists():
        raise DomainError("no_active_parts", f"Every part of {product.sku} is inactive: activate one first",
                          status_code=400)
    if has_parts:
        if qty is not None:
            raise DomainError("lines_required", f"{product.sku} is made of parts: send lines per part",
                              status_code=400)
        seen, rows = set(), []
        for line in lines or []:
            part = line["part"]
            if part.product_id != product.pk or not part.active:
                raise DomainError("unknown_part", f"{part.name} is not an active part of {product.sku}",
                                  {"part": part.pk}, status_code=400)
            if part.pk in seen:
                raise DomainError("duplicate_part", f"{part.name} is listed twice", {"part": part.pk}, status_code=400)
            seen.add(part.pk)
            rows.append({"part": part, "object_name": "", "qty_printed": line["qty_printed"]})
        if not rows and not failed:
            raise DomainError("lines_required", "Say how many pieces of each part came off the plate",
                              status_code=400)
        return rows
    if lines:
        raise DomainError("lines_not_allowed", f"{product.sku} has no parts: send qty", status_code=400)
    if qty is None and batch_units(batch).exists():
        qty = _plate_units(batch, run)
    if qty is None:
        if failed:
            return []
        raise DomainError("qty_required", "How many came off the plate?", {"qty": ["This field is required."]},
                          status_code=400)
    return [{"part": None, "implicit": True, "object_name": "", "qty_printed": qty}]


@transaction.atomic
def cancel_run(*, actor, run_id) -> PrintRun:
    run = _lock_run(run_id)
    if run.status != PrintRun.Status.PRINTING:
        raise DomainError("wrong_status", f"Run is {run.status}; only a printing run can be cancelled",
                          {"status": run.status})
    run.status = PrintRun.Status.CANCELLED
    run.save(update_fields=["status", "updated_at"])
    Printer.objects.filter(pk=run.printer_id).update(status=Printer.Status.FREE)
    batch = run.batch
    if (batch.status == PrintBatch.Status.IN_PROGRESS
            and not batch.runs.filter(status__in=LIVE_RUN).exists()):
        batch.status = PrintBatch.Status.PLANNED  # nothing printed yet: it can still be cancelled
        batch.save(update_fields=["status", "updated_at"])
        kind = unit_kind(batch.product)
        for unit in kind.units(batch).select_for_update(of=("self",)).filter(status="printing"):
            unit.status = kind.queued
            unit.save(update_fields=["status", "updated_at"])
    audit.log(actor, "update", "production_printrun", run.pk, {"status": "printing"}, {"status": "cancelled"})
    return run



# --- runs follow the printer (docs/04 "Batches follow the printer", P1.8) --------------------------
def _same_job_so_far(run, job) -> bool:
    """The A1 sends partial reports: the job's name and file may arrive apart. A run with one of them empty
    is the same job when the other matches (or is still empty)."""
    name, file = job
    return ((not run.job_name or not name or run.job_name == name)
            and (not run.job_file or not file or run.job_file == file))


def follow_runs(status, previous):
    """The bridge's report for an assigned printer (locked by record_statuses) starts, links and ends its
    runs. previous: (state, progress_pct, job_name, job_file, reported_at) before this report. A run whose
    figures can't be used waits in needs_review, off the printer, so the next print is recorded as usual."""
    previous_state, previous_progress, previous_job, previous_file, previous_at = previous
    job = (status.job_name, status.job_file)
    has_job = bool(status.job_name or status.job_file)
    if status.estimate_grams:
        _late_estimates(status, job)
    run = (PrintRun.objects.filter(printer_id=status.printer_id, status=PrintRun.Status.PRINTING)
           .values_list("pk", "batch_id").first())
    if run is not None:
        _lock(run[1])
        run = PrintRun.objects.select_for_update(of=("self",)).select_related("batch__product", "printer").get(pk=run[0])
        if not run.job_name and not run.job_file:
            if status.state in JOB_RUNNING and has_job and status.reported_at >= run.started_at:
                _link_run(run, status)  # started by hand: this is its job
            return
        same = (run.job_name, run.job_file) == job or (status.state in JOB_RUNNING and _same_job_so_far(run, job))
        if same and status.state in JOB_RUNNING:
            if job != (run.job_name, run.job_file) and has_job:  # the rest of the job's name or file arrived
                run.job_name, run.job_file = run.job_name or status.job_name, run.job_file or status.job_file
                run.save(update_fields=["job_name", "job_file", "updated_at"])
            return
        if same and status.state in JOB_ENDED:
            _end_run(run, status, status.progress_pct, stopped=False, ended_at=status.reported_at)
            return
        if (status.state == "idle" and previous_state in JOB_RUNNING
                and _same_job_so_far(run, (previous_job, previous_file))):
            _end_run(run, status, previous_progress, stopped=True, ended_at=status.reported_at)
            return
        if not (status.state in JOB_RUNNING and has_job):
            return
        # another job started without the old one being seen to end: that one stopped at its last report
        was_running = _same_job_so_far(run, (previous_job, previous_file)) and previous_state in JOB_RUNNING
        _end_run(run, status, previous_progress if was_running else None, stopped=True,
                 ended_at=previous_at if was_running and previous_at else status.reported_at)
    else:
        # no run printing on this printer: a new job starts one (unless it was running before already:
        # assigned mid-print, or its run was ended or cancelled by hand)
        if status.state not in JOB_RUNNING or not has_job:
            return
        if previous_state in JOB_RUNNING and (previous_job, previous_file) == job:
            return
    assignment = PrinterAssignment.objects.filter(printer_id=status.printer_id).first()
    if assignment is None:
        return
    batch = _lock(assignment.batch_id)
    printer = Printer.objects.get(pk=status.printer_id)  # locked by record_statuses
    try:
        with transaction.atomic():
            _open_run(actor=None, batch=batch, printer=printer, started_at=min(status.reported_at, timezone.now()),
                      via="bridge", job_name=status.job_name, job_file=status.job_file)
    except DomainError as exc:  # e.g. a closed batch or an unapproved lithophane: this print is not recorded
        audit.log(None, "update", "production_printbatch", batch.pk, {},
                  {"run_not_started": exc.code, "printer": printer.code, "job_name": status.job_name,
                   "via": "bridge"})


def _late_estimates(status, job):
    """A run that ended before its estimate was read is finished by the first report that has it."""
    waiting = (PrintRun.objects.filter(printer_id=status.printer_id, status=PrintRun.Status.NEEDS_REVIEW,
                                       job_name=job[0], job_file=job[1],
                                       printer_report__pending_reason="no_estimate")
               .values_list("pk", "batch_id"))
    for run_id, batch_id in waiting:
        _lock(batch_id)
        run = PrintRun.objects.select_for_update(of=("self",)).select_related("batch__product", "printer").get(pk=run_id)
        if run.status == PrintRun.Status.NEEDS_REVIEW:
            if not run.printer_report.get("objects_known") and status.objects_on_plate is not None:
                _snapshot_plate(run, status)  # read with the estimate
                run.save(update_fields=["printer_report", "objects_on_plate", "updated_at"])
            _finish_run_from_report(run, status)


def _link_run(run, status):
    before = {"started_at": run.started_at.isoformat()}
    run.job_name, run.job_file = status.job_name, status.job_file
    if status.reported_at > run.started_at:
        run.started_at = min(status.reported_at, timezone.now())  # the print really began now
        run.tariff = tariff.tariff_snapshot(tariff.tariff_at(run.started_at))
    run.save(update_fields=["job_name", "job_file", "started_at", "tariff", "updated_at"])
    audit.log(None, "update", "production_printrun", run.pk, before,
              {"job_name": run.job_name, "started_at": run.started_at.isoformat(), "via": "bridge"})


def _end_run(run, status, progress, stopped, ended_at):
    """Record what the printer said at the end (once), then close the run from it if possible. The end is
    never after the server's now (a bridge clock that runs ahead) nor before the start."""
    progress = progress or 0
    ended_at = max(min(ended_at, timezone.now()), run.started_at)
    state = "stopped" if stopped else status.state
    run.printer_report = {
        "ended_at": ended_at.isoformat(), "state": state,
        "progress_pct": 100 if state == "finished" else progress,
        "estimate_minutes": status.estimate_minutes,
        "hours": str((Decimal((ended_at - run.started_at) // timedelta(microseconds=1)) / Decimal(3_600_000_000))
                     .quantize(TWO)),
    }
    _snapshot_plate(run, status)
    run.save(update_fields=["printer_report", "objects_on_plate", "updated_at"])
    _finish_run_from_report(run, status)


def _snapshot_plate(run, status):
    """The plate's objects from the printer's report, on the run (each object one piece)."""
    if status.objects_on_plate is None:
        run.printer_report["objects_known"] = False
        run.objects_on_plate = []
        return
    skipped = set(status.skipped_objects or [])
    run.printer_report["objects_known"] = True
    run.objects_on_plate = [{"id": o.get("id", ""), "name": o.get("name", ""),
                             "skipped": bool(o.get("id")) and o.get("id") in skipped}
                            for o in status.objects_on_plate]


def _finish_run_from_report(run, status):
    """Grams from the estimate x the share printed, at the end time already recorded. Closes the run, or
    puts it in needs_review with a reason (the printer is free again); the finish form confirms it."""
    report = dict(run.printer_report)
    ended_at = datetime.fromisoformat(report["ended_at"])
    grams = _grams_by_slot(status, Decimal(report["progress_pct"]) / 100)
    report["grams"] = {k: str(v) for k, v in grams.items()}
    report["estimate_minutes"] = status.estimate_minutes or report.get("estimate_minutes")
    previous_reason = report.pop("pending_reason", None)
    reason = None
    if not status.estimate_grams:
        reason = "no_estimate"
    elif not grams:
        reason = "no_filament_used"
    else:
        spools = _spools_for(run.slot_spools, grams)
        if spools is None:
            reason = "spools_not_matched"
        else:
            try:
                with transaction.atomic():  # a refusal leaves nothing behind
                    _close_run(run, ended_at=ended_at, outcome=report["state"], spools=spools, finished_by="printer")
            except DomainError as exc:
                reason = exc.code  # e.g. spool_too_low
                run.refresh_from_db()
    unknown, plate_reason = _lines_from_plate(run)
    reason = reason or plate_reason
    if unknown:
        report["unknown_objects"] = unknown
    else:
        report.pop("unknown_objects", None)
    if reason:
        report["pending_reason"] = reason
    if reason or unknown:
        if run.status in (PrintRun.Status.PRINTING, PrintRun.Status.PRINTED):
            if run.status == PrintRun.Status.PRINTING:
                run.ended_at = ended_at
            run.status, run.outcome = PrintRun.Status.NEEDS_REVIEW, report["state"]
            _free_printer(run)
    elif run.status == PrintRun.Status.PRINTED:
        split_run_cost(run)
    run.printer_report = report
    run.save(update_fields=["printer_report", "status", "outcome", "ended_at", "updated_at"])
    if reason != previous_reason or not reason:
        audit.log(None, "update", "production_printrun", run.pk, {},
                  {"status": run.status, "printer_report": report, "via": "bridge"})


def _free_printer(run):
    """The printer is free again unless another run is printing on it."""
    if not PrintRun.objects.filter(printer_id=run.printer_id, status=PrintRun.Status.PRINTING).exclude(pk=run.pk).exists():
        Printer.objects.filter(pk=run.printer_id).update(status=Printer.Status.FREE)


def _spools_for(slot_spools, grams) -> list[dict] | None:
    """Spool usage rows for the grams per filament number, or None when one has no spool."""
    mapping = {str(k): v for k, v in (slot_spools or {}).items()}
    if len(mapping) == 1 and len(grams) == 1:  # one spool, one filament: whatever the numbers
        mapping = {next(iter(grams)): next(iter(mapping.values()))}
    if any(slot not in mapping for slot in grams):
        return None
    per_spool: dict[int, Decimal] = {}
    for slot, amount in grams.items():
        per_spool[mapping[slot]] = per_spool.get(mapping[slot], Decimal("0")) + amount
    spools = {s.pk: s for s in FilamentSpool.objects.filter(pk__in=per_spool)}
    if len(spools) != len(per_spool):
        return None
    return [{"spool": spools[pk], "grams_used": amount} for pk, amount in per_spool.items()]



# --- plate objects to part lines (docs/04 "Batches follow the printer", steps 4-5) -----------------
def _lines_from_plate(run) -> tuple[list[str], str | None]:
    """Build the run's lines from its plate snapshot. Returns (object names that match no part, a reason a
    person must confirm the pieces with the finish form, or None)."""
    from apps.catalog.matching import IMPLICIT, PartMatcher

    batch, product = run.batch, run.batch.product
    objects = run.objects_on_plate or []
    run.lines.all().delete()
    matcher = PartMatcher(product)
    known = (run.printer_report or {}).get("objects_known")
    units = batch_units(batch)
    if matcher.implicit and (not known or not objects) and units.exists():
        # the plate is unknown (or the bridge could not tell which one): a made-to-order plate holds its units
        PrintRunLine.objects.create(run=run, implicit=True, qty_printed=_plate_units(batch, run))
        return [], None
    if not known:
        return [], "no_objects"  # the plate is unknown: the pieces come from the finish form
    if matcher.implicit:
        if not objects:
            return [], "no_objects"
        PrintRunLine.objects.create(run=run, implicit=True, qty_printed=len(objects),
                                    qty_skipped=sum(1 for o in objects if o["skipped"]))
        return [], None
    if not objects:
        return [], "no_objects"
    groups: dict = {}
    for obj in objects:
        part = matcher.match(obj["name"])
        key = ("part", part.pk) if part is not None and part is not IMPLICIT else ("name", obj["name"])
        row = groups.setdefault(key, {"part": part if key[0] == "part" else None, "names": [], "printed": 0,
                                      "skipped": 0})
        row["names"].append(obj["name"])
        row["printed"] += 1
        row["skipped"] += 1 if obj["skipped"] else 0
    unknown = []
    for key, row in groups.items():
        PrintRunLine.objects.create(run=run, part=row["part"], object_name=row["names"][0] if key[0] == "name" else "",
                                    qty_printed=row["printed"], qty_skipped=row["skipped"])
        if key[0] == "name":
            unknown.append(key[1])
    return unknown, None


@transaction.atomic
def resolve_run(*, actor, run_id, parts: dict, remember=True) -> PrintRun:
    """A person picks the part for object names that matched none (parts: {object name: ProductPart}).
    With remember, the names are saved so the next plates match by themselves."""
    from apps.catalog import services as catalog

    run = _lock_run(run_id)
    if run.status != PrintRun.Status.NEEDS_REVIEW:
        raise DomainError("wrong_status", f"Run is {run.status}; only a run in needs_review is resolved",
                          {"status": run.status})
    if (run.printer_report or {}).get("pending_reason") == "no_estimate":
        raise DomainError("waiting_for_estimate", "The printer's estimate is still awaited; its plate is read "
                          "again with it. Resolve after it arrives, or confirm with the finish form")
    product = run.batch.product
    open_lines = {ln.object_name: ln for ln in run.lines.filter(part__isnull=True, implicit=False)}
    unknown_names = sorted(set(parts) - set(open_lines))
    if unknown_names:
        raise DomainError("unknown_object", "These names are not waiting on this run", {"parts": unknown_names},
                          status_code=400)
    for name, part in parts.items():
        if part.product_id != product.pk or not part.active:
            raise DomainError("unknown_part", f"{part.name} is not an active part of {product.sku}",
                              {"part": part.pk}, status_code=400)
    for name, part in parts.items():
        line = open_lines[name]
        same = run.lines.filter(part=part).first()
        if same is not None:  # another name of the same part: one line per part
            same.qty_printed += line.qty_printed
            same.qty_skipped += line.qty_skipped
            same.save(update_fields=["qty_printed", "qty_skipped"])
            line.delete()
        else:
            line.part, line.object_name = part, ""
            line.save(update_fields=["part", "object_name"])
        if remember and name.strip():  # an object without a name cannot be remembered
            catalog.remember_alias(actor=actor, part=part, object_name=name)
    report = dict(run.printer_report or {})
    still = sorted(run.lines.filter(part__isnull=True, implicit=False).values_list("object_name", flat=True))
    if still:
        report["unknown_objects"] = still
    else:
        report.pop("unknown_objects", None)
    if not still and not report.get("pending_reason"):
        run.status = PrintRun.Status.PRINTED
        split_run_cost(run)
    run.printer_report = report
    run.save(update_fields=["printer_report", "status", "updated_at"])
    audit.log(actor, "update", "production_printrun", run.pk, {"status": "needs_review"},
              {"status": run.status, "resolved": {n: p.pk for n, p in parts.items()}, "remember": remember})
    return run



# --- QC per run (docs/04 "Plan, assign, print", step 4) --------------------------------------------
@transaction.atomic
def qc_run(*, actor, run_id, lines=None) -> PrintRun:
    """Good and rejected pieces per line: [{"line": id, "qty_good", "qty_rejected"}]. A failed or stopped
    run may send none: every piece is then rejected. No stock moves here; the batch close does that."""
    run = _lock_run(run_id)
    if run.status != PrintRun.Status.PRINTED:
        raise DomainError("wrong_status", f"Run is {run.status}; QC needs a printed run", {"status": run.status})
    if run.batch.product.tracking_level == run.batch.product.Tracking.UNIT:
        raise DomainError("unit_qc_required", "Lithophane runs are checked unit by unit when the batch closes")
    current = {ln.pk: ln for ln in run.lines.select_for_update().order_by("id")}
    ended_badly = run.outcome in (PrintRun.Outcome.FAILED, PrintRun.Outcome.STOPPED)
    if lines is None or (not lines and ended_badly):
        if not ended_badly:
            raise DomainError("lines_required", "Count the good and rejected pieces of every line",
                              {"lines": sorted(current)}, status_code=400)
        lines = [{"line": pk, "qty_good": 0, "qty_rejected": ln.qty_printed - ln.qty_skipped}
                 for pk, ln in current.items()]
    given = {}
    for row in lines:
        pk = row["line"]
        if pk not in current:
            raise DomainError("unknown_line", f"Line {pk} is not on this run", {"line": pk}, status_code=400)
        if pk in given:
            raise DomainError("duplicate_line", f"Line {pk} is listed twice", {"line": pk}, status_code=400)
        given[pk] = row
    missing = sorted(set(current) - set(given))
    if missing:
        raise DomainError("lines_required", "Count the good and rejected pieces of every line", {"lines": missing},
                          status_code=400)
    for pk, row in given.items():
        line = current[pk]
        if ended_badly and row["qty_good"]:
            raise DomainError("failed_run_all_rejected", "A failed or stopped run is all rejected: its whole cost is "
                              "waste (docs/05)", {"line": pk})
        expected = line.qty_printed - line.qty_skipped
        if row["qty_good"] + row["qty_rejected"] != expected:
            raise DomainError("qty_mismatch", f"Good plus rejected must equal the {expected} pieces of this line",
                              {"line": pk, "expected": expected})
    for pk, row in given.items():
        line = current[pk]
        line.qty_good, line.qty_rejected = row["qty_good"], row["qty_rejected"]
        line.save(update_fields=["qty_good", "qty_rejected"])
    run.status = PrintRun.Status.QC_DONE
    run.save(update_fields=["status", "updated_at"])
    audit.log(actor, "update", "production_printrun", run.pk, {"status": "printed"},
              {"status": "qc_done", "lines": {str(pk): [r["qty_good"], r["qty_rejected"]] for pk, r in given.items()}})
    return run



# --- batch summary and cost (docs/05 "Cost snapshot", P1.8) ----------------------------------------
COUNTED_RUN = (PrintRun.Status.NEEDS_REVIEW, PrintRun.Status.PRINTED, PrintRun.Status.QC_DONE)
BAD_END = (PrintRun.Outcome.FAILED, PrintRun.Outcome.STOPPED)


def _summary_parts(batch):
    """[(key, name, qty per product, part or None)]: the product's active parts, or the whole product."""
    parts = list(ProductPart.objects.filter(product_id=batch.product_id, active=True).order_by("id"))
    if not parts:
        return [("whole", batch.product.name, 1, None)]
    return [(p.pk, p.name, p.qty_per_product, p) for p in parts]


def batch_summary(batch) -> dict:
    """Per part: needed, printed, good, rejected, awaiting QC, in parts stock, still to print; and the
    complete products (the lowest good // qty per product). No money here."""
    rows = []
    lines = list(PrintRunLine.objects.filter(run__batch=batch, run__status__in=COUNTED_RUN)
                 .values("part_id", "implicit", "qty_printed", "qty_skipped", "qty_good", "qty_rejected",
                         "run__status", "run__outcome"))
    lithophane = batch.product.tracking_level == batch.product.Tracking.UNIT  # any made-to-order kind
    kind = unit_kind(batch.product)
    units = list(kind.units(batch).values_list("status", flat=True)) if lithophane else []
    for key, name, per, part in _summary_parts(batch):
        mine = [ln for ln in lines if (ln["part_id"] == key if part else ln["implicit"])]
        printed = sum(ln["qty_printed"] - ln["qty_skipped"] for ln in mine)
        done = [ln for ln in mine if ln["run__status"] == PrintRun.Status.QC_DONE]
        good, rejected = sum(ln["qty_good"] for ln in done), sum(ln["qty_rejected"] for ln in done)
        # a failed or stopped run is all rejected (docs/05), also before its QC: never counted as coming
        bad = [ln for ln in mine if ln["run__status"] != PrintRun.Status.QC_DONE and ln["run__outcome"] in BAD_END]
        rejected += sum(ln["qty_printed"] - ln["qty_skipped"] for ln in bad)
        awaiting = printed - sum(ln["qty_printed"] - ln["qty_skipped"] for ln in done + bad)
        if lithophane:  # checked per unit: printed units not yet checked are the ones awaiting
            good, rejected = units.count(kind.good), units.count(kind.rejected)
            if kind is HONEYCOMB:
                rejected = 0  # a built piece is a reject only once the batch's QC is done
            awaiting = units.count("printing") if printed else 0
            stored = PrintBatch.objects.filter(pk=batch.pk).values("status", "qty_good", "qty_rejected").first()
            if stored and stored["status"] == PrintBatch.Status.CLOSED:
                # its QC counts (read fresh): a rejected unit may be on a newer plate by now; a late reject moves
                # one from good to rejected
                good, rejected, awaiting = stored["qty_good"], stored["qty_rejected"], 0
        stock = inventory.parts_available(part) if part is not None else 0
        needed = per * batch.qty_planned
        rows.append({
            "part": part.pk if part else None, "name": name, "qty_per_product": per, "needed": needed,
            "printed": printed, "good": good, "rejected": rejected, "awaiting_qc": max(0, awaiting),
            "in_part_stock": stock, "to_print": max(0, needed - good - max(0, awaiting) - stock),
        })
    complete = min((r["good"] // r["qty_per_product"] for r in rows), default=0)
    with_stock = min(((r["good"] + r["in_part_stock"]) // r["qty_per_product"] for r in rows), default=0)
    if batch.status == PrintBatch.Status.CLOSED:  # what the close made, parts stock included
        complete = with_stock = batch.qty_good
    return {"batch": batch.pk, "target": batch.qty_planned, "parts": rows, "complete_products": complete,
            "complete_with_part_stock": with_stock}


def _good_piece_costs(runs) -> tuple[dict, Decimal]:
    """({part id or "whole": (cost of the good pieces, good pieces)}, waste) over the given runs (lines
    prefetched). Failed and stopped runs are waste as a whole; rejected and skipped pieces at their cost."""
    waste = Decimal(0)
    good_cost: dict = {}
    for run in runs:
        whole, lines = run_waste(run)
        waste += whole + sum((skipped + rejected for _, skipped, rejected in lines), Decimal(0))
        if whole or run.status != PrintRun.Status.QC_DONE:
            continue
        for ln in run.lines.all():
            key = ln.part_id if not ln.implicit else "whole"
            cost, pieces = good_cost.get(key, (Decimal(0), 0))
            good_cost[key] = (cost + ln.unit_cost * ln.qty_good, pieces + ln.qty_good)
    return good_cost, waste


def run_waste(run) -> tuple[Decimal, list]:
    """One run's waste, the same for the batch cost, the close and the waste report:
    (its whole cost when the run is waste as a whole, [(line, skipped cost, rejected cost)]). A failed or
    stopped run is waste as a whole, and so is a QC'd run whose lines hold no piece."""
    lines = list(run.lines.all())
    total = run.filament_cost + run.electricity_cost + run.wear_cost
    if run.outcome in BAD_END:
        return total, []
    if run.status == PrintRun.Status.QC_DONE and lines and not any(ln.qty_printed for ln in lines):
        return total, []
    if run.status == PrintRun.Status.QC_DONE and not lines:
        return total, []  # QC'd with nothing on it: nothing to sell
    rejected_counted = run.status == PrintRun.Status.QC_DONE
    return Decimal(0), [(ln, ln.unit_cost * ln.qty_skipped, ln.unit_cost * ln.qty_rejected if rejected_counted
                         else Decimal(0)) for ln in lines]


def _q(value) -> str:
    return str(money(value))


def batch_costing(batch) -> dict:
    """The money side (core.view_costs): run costs, each part's cost, waste, product cost and the cost per
    good unit."""
    runs = list(batch.runs.exclude(status=PrintRun.Status.CANCELLED).prefetch_related("lines").order_by("id"))
    run_rows = [{"run": r.pk, "status": r.status, "outcome": r.outcome, "filament_cost": _q(r.filament_cost),
                 "electricity_cost": _q(r.electricity_cost), "wear_cost": _q(r.wear_cost),
                 "total": _q(r.filament_cost + r.electricity_cost + r.wear_cost)} for r in runs]
    total = sum((r.filament_cost + r.electricity_cost + r.wear_cost for r in runs), Decimal(0))
    answer = {
        "filament_cost": _q(sum((r.filament_cost for r in runs), Decimal(0))),
        "electricity_cost": _q(sum((r.electricity_cost for r in runs), Decimal(0))),
        "wear_cost": _q(sum((r.wear_cost for r in runs), Decimal(0))),
        "batch_cost": _q(total), "runs": run_rows,
    }
    summary = batch_summary(batch)
    if batch.product.tracking_level == batch.product.Tracking.UNIT:
        # lithophane: a unit's cost is the finished runs' cost / units they printed; a failed or stopped run is
        # waste as a whole, and rejected units are waste at the unit cost (as run_waste counts them)
        finished = [r for r in runs if r.outcome not in BAD_END]
        bad = sum((r.filament_cost + r.electricity_cost + r.wear_cost for r in runs if r.outcome in BAD_END), Decimal(0))
        printed = sum(ln.qty_printed - ln.qty_skipped for r in finished for ln in r.lines.all())
        finished_cost = sum((r.filament_cost + r.electricity_cost + r.wear_cost for r in finished), Decimal(0))
        piece = money(finished_cost / printed) if printed else None
        row = summary["parts"][0]
        waste = bad + (piece or Decimal(0)) * row["rejected"]
        complete = summary["complete_products"]
        per_product = money(waste / complete) if complete else None
        unit = money(piece + per_product) if complete and piece is not None else None
        return {**answer, "parts": [{"part": None, "name": row["name"], "good": row["good"],
                                     "piece_cost": _q(piece) if piece is not None else None}],
                "waste": _q(waste), "product_cost": _q(piece) if piece is not None else None,
                "waste_per_product": _q(per_product) if per_product is not None else None,
                "complete_products": complete, "cost_per_good_unit": _q(unit) if unit is not None else None}
    good_cost, waste = _good_piece_costs(runs)
    parts, product_cost, known = [], Decimal(0), True
    for row in summary["parts"]:
        key = row["part"] if row["part"] is not None else "whole"
        cost, pieces = good_cost.get(key, (Decimal(0), 0))
        piece = money(cost / pieces) if pieces else None
        parts.append({"part": row["part"], "name": row["name"], "good": pieces, "piece_cost": _q(piece) if piece is not None else None})
        if piece is None:
            known = False
        else:
            product_cost += piece * row["qty_per_product"]
    complete = summary["complete_products"]
    per_product = money(waste / complete) if complete else None
    unit = money(product_cost + per_product) if complete and known else None
    if batch.status == PrintBatch.Status.CLOSED:  # what the close recorded (it may have used parts stock)
        complete, unit = batch.qty_good, batch.cost_per_good_unit
        per_product = money(waste / complete) if complete else None
    return {**answer, "parts": parts, "waste": _q(waste), "product_cost": _q(product_cost) if known else None,
            "waste_per_product": _q(per_product) if per_product is not None else None, "complete_products": complete,
            "cost_per_good_unit": _q(unit) if unit is not None else None}



# --- closing a batch (docs/04 "Plan, assign, print", step 6) ---------------------------------------
def _expect_runs_closed(batch, lithophane=False):
    """Nothing may be printing, waiting for a person or (except lithophane) waiting for QC."""
    still = [PrintRun.Status.PRINTING, PrintRun.Status.NEEDS_REVIEW] + ([] if lithophane else [PrintRun.Status.PRINTED])
    open_runs = list(batch.runs.filter(status__in=still).values_list("pk", "status"))
    if open_runs:
        raise DomainError("runs_open", "Some runs are still printing, waiting for a person or for QC",
                          {"runs": [{"run": pk, "status": st} for pk, st in open_runs]})
    done = PrintRun.Status.PRINTED if lithophane else PrintRun.Status.QC_DONE  # lithophane runs: QC'd per unit
    if not batch.runs.filter(status=done).exists():
        raise DomainError("nothing_printed", "Nothing was printed on this batch: cancel it instead")


def _close(batch, *, actor, cost_per_good_unit):
    """The batch is closed: its times from its runs, its printers unassigned."""
    times = batch.runs.exclude(status=PrintRun.Status.CANCELLED).aggregate(start=Min("started_at"), end=Max("ended_at"))
    batch.started_at, batch.ended_at = times["start"] or batch.started_at, times["end"] or batch.ended_at
    batch.status = PrintBatch.Status.CLOSED
    batch.cost_per_good_unit = cost_per_good_unit
    batch.save()
    freed = list(batch.assignments.values_list("printer__code", flat=True))
    batch.assignments.all().delete()
    return freed


@transaction.atomic
def close_batch(*, actor, batch_id, use_part_stock=True, location="") -> tuple:
    """Complete products into stock, leftover good parts into parts stock (docs/04 step 6). Returns
    (batch, product lot or None, [parts lots])."""
    list(Printer.objects.select_for_update(of=("self",)).filter(assignment__batch_id=batch_id).order_by("pk"))
    batch = _lock(batch_id)
    if batch.product.tracking_level == batch.product.Tracking.UNIT:
        raise DomainError("unit_qc_required", "A lithophane batch closes with its unit QC (rejected_units)")
    _expect_status(batch, PrintBatch.Status.IN_PROGRESS)
    _expect_runs_closed(batch)
    runs = list(batch.runs.filter(status=PrintRun.Status.QC_DONE).prefetch_related("lines").order_by("id"))
    good_cost, waste = _good_piece_costs(runs)
    parts = _summary_parts(batch)
    if use_part_stock:  # lock the parts lots first (part id order), so the count below holds until they are used
        inventory.lock_parts([part for _, _, _, part in parts if part is not None])
    stock = {key: inventory.parts_available(part) if part is not None and use_part_stock else 0
             for key, _, _, part in parts}
    complete = min(((good_cost.get(key, (0, 0))[1] + stock[key]) // per for key, _, per, _ in parts), default=0)

    total, used = Decimal(0), {}
    for key, name, per, part in parts:  # parts in id order: the lock order for parts stock
        cost, good = good_cost.get(key, (Decimal(0), 0))
        piece = cost / good if good else Decimal(0)
        need = complete * per
        from_batch = min(good, need)
        used[key] = from_batch
        total += piece * from_batch
        if need > from_batch:
            for lot, n, unit_cost in inventory.use_parts(actor=actor, part=part, qty=need - from_batch, batch=batch):
                total += unit_cost * n
    product_cost = money(total / complete) if complete else None
    lot = None
    if complete:
        lot = inventory.receive_batch(actor=actor, batch=batch, qty=complete, unit_cost=product_cost, location=location)
    leftovers = []
    for key, (cost, good) in good_cost.items():
        if key == "whole":
            continue
        left = good - used.get(key, 0)
        if left > 0:
            part = ProductPart.objects.get(pk=key)
            leftovers.append(inventory.receive_parts(actor=actor, part=part, batch=batch, qty=left,
                                                     unit_cost=money(cost / good)))
    rejected = sum(ln.qty_rejected for run in runs for ln in run.lines.all())
    before = {"status": batch.status}
    batch.qty_good, batch.qty_rejected = complete, rejected
    unit = money(product_cost + waste / complete) if complete else None
    freed = _close(batch, actor=actor, cost_per_good_unit=unit)
    audit.log(actor, "update", "production_printbatch", batch.pk, before,
              {"status": "closed", "complete": complete, "rejected_pieces": rejected, "lot": getattr(lot, "pk", None),
               "parts_left": {str(p.part_id): p.on_hand for p in leftovers}, "printers_unassigned": freed,
               "used_part_stock": use_part_stock})
    return batch, lot, leftovers



# --- the waste report (docs/05 "Cost snapshot", P1.8) ----------------------------------------------
def _ist_range(date_from, date_to):
    import datetime as dt
    from zoneinfo import ZoneInfo

    from django.conf import settings

    tz = ZoneInfo(settings.TIME_ZONE)
    start = dt.datetime.combine(date_from, dt.time(0), tzinfo=tz)
    end = dt.datetime.combine(date_to + dt.timedelta(days=1), dt.time(0), tzinfo=tz)
    return start, end


def waste_report(date_from, date_to, product=None) -> dict:
    """What was never sold, in money, for runs that ended in the period (IST days, both included) and parts
    scrapped in it: per product and part, the failed runs per product, the total and its share of the print cost."""
    from apps.inventory.models import PartStockMovement

    start, end = _ist_range(date_from, date_to)
    runs = (PrintRun.objects.filter(ended_at__gte=start, ended_at__lt=end).exclude(status=PrintRun.Status.CANCELLED)
            .select_related("batch__product").prefetch_related("lines__part"))
    if product is not None:
        runs = runs.filter(batch__product=product)
    rows: dict = {}
    products: dict = {}
    print_cost = waste = Decimal(0)

    def row(prod, part, unmatched=""):
        key = (prod.pk, part.pk if part else None, unmatched)
        return rows.setdefault(key, {"product": prod.pk, "sku": prod.sku, "part": part.pk if part else None,
                                     "name": part.name if part else (unmatched or prod.name), "unmatched": bool(unmatched),
                                     "rejected": 0, "rejected_cost": Decimal(0), "skipped": 0, "skipped_cost": Decimal(0),
                                     "scrapped": 0, "scrapped_cost": Decimal(0)})

    for run in runs.select_related("batch"):
        prod = run.batch.product
        run_total = run.filament_cost + run.electricity_cost + run.wear_cost
        print_cost += run_total
        whole, lines = run_waste(run)  # the same rules as the batch cost and the close
        if whole:
            p = products.setdefault(prod.pk, {"product": prod.pk, "sku": prod.sku, "failed_runs": 0,
                                              "failed_cost": Decimal(0)})
            p["failed_runs"] += 1
            p["failed_cost"] += whole
            waste += whole
            continue
        for ln, skipped, rejected in lines:
            # a name still waiting for its part is its own row, never the whole product's
            r = row(prod, ln.part, "" if ln.part or ln.implicit else ln.object_name or "(no name)")
            r["skipped"] += ln.qty_skipped
            r["skipped_cost"] += skipped
            if rejected:
                r["rejected"] += ln.qty_rejected
            r["rejected_cost"] += rejected
            waste += skipped + rejected
    scraps = (PartStockMovement.objects.filter(movement_type="scrap", occurred_at__gte=start, occurred_at__lt=end)
              .select_related("lot__part__product"))
    if product is not None:
        scraps = scraps.filter(lot__part__product=product)
    for mv in scraps:
        part = mv.lot.part
        r = row(part.product, part)
        r["scrapped"] += mv.qty
        r["scrapped_cost"] += mv.lot.unit_cost * mv.qty
        waste += mv.lot.unit_cost * mv.qty
    out = []
    for r in sorted(rows.values(), key=lambda r: (r["sku"], r["part"] or 0, r["name"])):
        total = r["rejected_cost"] + r["skipped_cost"] + r["scrapped_cost"]
        out.append({**r, "rejected_cost": _q(r["rejected_cost"]), "skipped_cost": _q(r["skipped_cost"]),
                    "scrapped_cost": _q(r["scrapped_cost"]), "total": _q(total)})
    share = (waste * 100 / print_cost).quantize(Decimal("0.1")) if print_cost else Decimal("0.0")
    return {"from": date_from.isoformat(), "to": date_to.isoformat(), "total": _q(waste),
            "print_cost": _q(print_cost), "share_pct": str(share), "parts": out,
            "failed_runs": [{**p, "failed_cost": _q(p["failed_cost"])}
                            for p in sorted(products.values(), key=lambda p: p["sku"])]}


# ---- lithophane instant estimate (docs/05 "Lithophane estimate") -----------------------------------------


def _rule_setting(key) -> Decimal:
    """A numeric setting inside its SETTING_RULES range (coefficients may be negative), or 409 invalid_setting."""
    from decimal import InvalidOperation

    from apps.core.services import SETTING_RULES, get_decimal

    _, low, high = SETTING_RULES[key]
    try:
        value = get_decimal(key)
    except (InvalidOperation, ValueError):
        value = None
    if value is None or not value.is_finite() or not Decimal(low) <= value <= Decimal(high):
        raise DomainError("invalid_setting", f"Setting {key} is not a valid number", {"key": key})
    return value


def estimate_lithophane(*, volume_mm3, height_mm, detail_mm) -> dict:
    """Grams, minutes and layers of a standing lithophane panel from its geometry stats
    (lithophane_geometry.stats), by the fitted settings, so it can be retuned without a deploy.

    grams = volume_cm3 x density x flow; layers = ceil(height / layer_mm) (printed standing);
    minutes = a + b x grams + c x layers + d x detail_mm, at least 1."""
    from decimal import InvalidOperation

    try:
        volume, height, detail = (Decimal(str(v)) for v in (volume_mm3, height_mm, detail_mm))
    except (InvalidOperation, ValueError, TypeError):
        volume = height = detail = Decimal("NaN")
    # a 256 mm panel 10 mm thick is far beyond any real panel; the caps keep crafted input from huge numbers
    limits = (Decimal(256 * 256 * 10), Decimal(256), Decimal(10_000_000))
    if any(not v.is_finite() or not 0 <= v <= cap for v, cap in zip((volume, height, detail), limits)):
        raise DomainError("validation_error", "Volume, height and detail must be finite, not negative and of a "
                          "real panel's size",
                          status_code=400)
    grams = volume / 1000 * _rule_setting("lithophane_density") * _rule_setting("lithophane_flow_factor")
    layers = int((height / _rule_setting("lithophane_layer_mm")).to_integral_value(rounding="ROUND_CEILING"))
    minutes = (_rule_setting("lithophane_minutes_a") + _rule_setting("lithophane_minutes_b") * grams
               + _rule_setting("lithophane_minutes_c") * layers + _rule_setting("lithophane_minutes_d") * detail)
    return {
        "grams": grams.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
        "minutes": max(1, int(minutes.to_integral_value(rounding=ROUND_HALF_UP))),
        "layers": layers,
    }
