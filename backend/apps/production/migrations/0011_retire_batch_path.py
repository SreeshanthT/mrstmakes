"""Every batch planned on one printer moves onto the run path (docs/05, #119), before its columns go.
Its run was backfilled in 0007 (times, spools, report, costs, an implicit line when the product has no parts).

- planned: the printer is cleared; printers are assigned to it like any batch.
- printing: in_progress; the printer is assigned to it (with the batch's spools), so the open run carries on.
  A run the old path left waiting for a person becomes needs_review, at the end the printer gave.
- printed: in_progress, its run QC'd per run. When the product has parts the run has no lines (the old path
  never knew them): needs_review, so a person enters the pieces (the spools taken are kept).
- qc_done: closed, at the cost per good unit its lot was received at; a run of a product with parts gets
  one implicit line with the batch's counts, so its rejects stay waste and its good pieces are counted.
- cancelled: stays cancelled."""
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations

TWO = Decimal("0.01")
OUTCOMES = ("finished", "failed", "stopped")


def money(value):
    return Decimal(value).quantize(TWO, rounding=ROUND_HALF_UP)


def forwards(apps, schema_editor):
    Batch = apps.get_model("production", "PrintBatch")
    Run = apps.get_model("production", "PrintRun")
    Line = apps.get_model("production", "PrintRunLine")
    Assignment = apps.get_model("production", "PrinterAssignment")
    Part = apps.get_model("catalog", "ProductPart")
    with_parts = set(Part.objects.values_list("product_id", flat=True))

    for batch in Batch.objects.filter(printer__isnull=False).select_related("product").order_by("pk"):
        runs = Run.objects.filter(batch=batch).exclude(status="cancelled").order_by("-id")
        last = runs.first()
        cost = batch.filament_cost + batch.electricity_cost + batch.wear_cost
        if batch.status == "printing":
            batch.status = "in_progress"
            if not Assignment.objects.filter(printer_id=batch.printer_id).exists():
                Assignment.objects.create(printer_id=batch.printer_id, batch=batch,
                                          slot_spools=batch.slot_spools or {})
            report = batch.printer_report or {}
            if last is not None and last.status == "printing" and report.get("pending_reason"):
                ended = report.get("ended_at")
                last.status = "needs_review"
                last.outcome = report.get("state") if report.get("state") in OUTCOMES else "finished"
                last.ended_at = datetime.fromisoformat(ended) if ended else last.ended_at
                last.printer_report = report
                last.save()
                apps.get_model("catalog", "Printer").objects.filter(pk=batch.printer_id).update(status="free")
        elif batch.status == "printed":
            batch.status = "in_progress"
            if (last is not None and last.status == "printed" and batch.product_id in with_parts
                    and not Line.objects.filter(run=last).exists()):
                last.status = "needs_review"
                last.printer_report = {**(last.printer_report or {}), "pending_reason": "no_objects"}
                last.save()
        elif batch.status == "qc_done":
            batch.status = "closed"
            if batch.qty_good and batch.product.tracking_level != "unit":  # lithophane: batch cost / good, live
                batch.cost_per_good_unit = money(cost / batch.qty_good)
            if last is not None and not Line.objects.filter(run=last).exists():
                pieces = batch.qty_good + batch.qty_rejected
                Line.objects.create(run=last, implicit=True, qty_printed=pieces, qty_good=batch.qty_good,
                                    qty_rejected=batch.qty_rejected, cost=money(cost),
                                    unit_cost=money(cost / pieces) if pieces else Decimal(0))
                if last.status == "printed":
                    last.status = "qc_done"
                    last.save()
        batch.printer = None
        batch.save()


def backwards(apps, schema_editor):
    pass  # the runs hold every figure; the batch-level path is gone


class Migration(migrations.Migration):
    dependencies = [
        ("production", "0010_batch_unit_cost"),
        ("catalog", "0006_production_manager_parts"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
