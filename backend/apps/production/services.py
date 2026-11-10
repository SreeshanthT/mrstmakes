"""All production rules. Views call these; Celery tasks and webhooks can too."""
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.catalog.models import FilamentSpool, Printer
from apps.core import audit
from apps.core.exceptions import DomainError
from apps.core.services import get_decimal
from apps.inventory import services as inventory

from .models import BatchSpoolUsage, PrintBatch

TWO = Decimal("0.01")


def money(value) -> Decimal:
    return Decimal(value).quantize(TWO, rounding=ROUND_HALF_UP)


def next_batch_no(printer) -> str:
    """MSM-YYYYMMDD-P<printer id>-NN, NN counts the day's batches on that printer."""
    today = timezone.localdate()
    prefix = f"MSM-{today:%Y%m%d}-P{printer.pk}-"
    count = PrintBatch.objects.filter(batch_no__startswith=prefix).count()
    return f"{prefix}{count + 1:02d}"


def _expect_status(batch, *allowed):
    if batch.status not in allowed:
        raise DomainError(
            "wrong_status",
            f"Batch is {batch.status}; this needs {' or '.join(allowed)}",
            {"status": batch.status},
        )


def _lock(batch_id) -> PrintBatch:
    return PrintBatch.objects.select_for_update().select_related("printer", "product").get(pk=batch_id)


@transaction.atomic
def plan_batch(*, actor, printer, product, qty_planned) -> PrintBatch:
    if not printer.active:
        raise DomainError("printer_inactive", "This printer is not active")
    if not product.active:
        raise DomainError("product_inactive", "This product is not active")
    batch = PrintBatch.objects.create(
        batch_no=next_batch_no(printer), printer=printer, product=product, qty_planned=qty_planned
    )
    audit.log(actor, "create", "production_printbatch", batch.pk, after={"batch_no": batch.batch_no})
    return batch


@transaction.atomic
def start_batch(*, actor, batch_id) -> PrintBatch:
    batch = _lock(batch_id)
    _expect_status(batch, PrintBatch.Status.PLANNED)
    printer = Printer.objects.select_for_update().get(pk=batch.printer_id)
    if printer.status != Printer.Status.FREE:
        raise DomainError("printer_not_free", f"Printer {printer.code} is {printer.status}")
    unapproved = batch.lithophane_units.filter(approved_at__isnull=True).count()
    if unapproved:
        raise DomainError(
            "lithophane_not_approved", "Customer has not approved every lithophane in this batch",
            {"units": unapproved},
        )
    batch.status = PrintBatch.Status.PRINTING
    batch.started_at = timezone.now()
    batch.electricity_rate = get_decimal("electricity_rate_per_kwh")  # snapshot
    batch.save()
    printer.status = Printer.Status.BUSY
    printer.save(update_fields=["status", "updated_at"])
    audit.log(actor, "update", "production_printbatch", batch.pk, {"status": "planned"}, {"status": "printing"})
    return batch


@transaction.atomic
def finish_batch(*, actor, batch_id, ended_at, spools) -> PrintBatch:
    """spools: list of {"spool": FilamentSpool, "grams_used": Decimal}."""
    batch = _lock(batch_id)
    _expect_status(batch, PrintBatch.Status.PRINTING)
    if ended_at < batch.started_at:
        raise DomainError("bad_end_time", "End time is before the start time")
    if not spools:
        raise DomainError("no_spools", "Enter the grams used for at least one spool")

    filament_cost = Decimal("0")
    for entry in spools:
        spool = FilamentSpool.objects.select_for_update().get(pk=entry["spool"].pk)
        grams = Decimal(entry["grams_used"])
        if grams > spool.grams_left:
            raise DomainError(
                "spool_too_low", f"Spool #{spool.pk} has only {spool.grams_left} g left",
                {"spool_id": spool.pk},
            )
        BatchSpoolUsage.objects.create(batch=batch, spool=spool, grams_used=grams)
        spool.grams_left -= grams
        spool.save(update_fields=["grams_left", "updated_at"])
        filament_cost += grams / 1000 * spool.cost_per_kg

    hours = Decimal((ended_at - batch.started_at).total_seconds()) / Decimal(3600)
    electricity = hours * batch.printer.avg_watts / 1000 * batch.electricity_rate

    batch.ended_at = ended_at
    batch.filament_cost = money(filament_cost)
    batch.electricity_cost = money(electricity)
    batch.status = PrintBatch.Status.PRINTED
    batch.save()
    Printer.objects.filter(pk=batch.printer_id).update(status=Printer.Status.FREE)
    audit.log(actor, "update", "production_printbatch", batch.pk, {"status": "printing"}, {"status": "printed"})
    return batch


def cost_per_good_unit(batch) -> Decimal | None:
    """Batch cost divided by good units, so rejects are paid for by the good ones."""
    if not batch.qty_good:
        return None
    return money((batch.filament_cost + batch.electricity_cost) / batch.qty_good)


@transaction.atomic
def qc_batch(*, actor, batch_id, qty_good, qty_rejected, location="") -> tuple:
    """Returns (batch, lot). Only good units become stock."""
    batch = _lock(batch_id)
    _expect_status(batch, PrintBatch.Status.PRINTED)
    if qty_good + qty_rejected != batch.qty_planned:
        raise DomainError(
            "qty_mismatch",
            f"Good plus rejected must equal the {batch.qty_planned} units on the plate",
            {"qty_planned": batch.qty_planned},
        )
    batch.qty_good, batch.qty_rejected = qty_good, qty_rejected
    batch.status = PrintBatch.Status.QC_DONE
    batch.save()
    lot = None
    if qty_good:
        lot = inventory.receive_batch(
            actor=actor, batch=batch, qty=qty_good, unit_cost=cost_per_good_unit(batch), location=location
        )
    audit.log(
        actor, "update", "production_printbatch", batch.pk, {"status": "printed"},
        {"status": "qc_done", "good": qty_good, "rejected": qty_rejected},
    )
    return batch, lot


@transaction.atomic
def cancel_batch(*, actor, batch_id) -> PrintBatch:
    batch = _lock(batch_id)
    _expect_status(batch, PrintBatch.Status.PLANNED, PrintBatch.Status.PRINTING)
    if batch.status == PrintBatch.Status.PRINTING:
        Printer.objects.filter(pk=batch.printer_id).update(status=Printer.Status.FREE)
    before = batch.status
    batch.status = PrintBatch.Status.CANCELLED
    batch.save()
    audit.log(actor, "update", "production_printbatch", batch.pk, {"status": before}, {"status": "cancelled"})
    return batch
