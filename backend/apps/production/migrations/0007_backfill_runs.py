"""Every batch that was started gets the run it was printed in (docs/05 "Cost snapshot", P1.8): its times,
job, spools, report, wear rate and costs, the batch's flat electricity rate as a whole-day tariff, its spool
usage, and one implicit line with the batch's counts (not for products with parts: the old path did not
say which parts were printed). The cost per good unit stays the same."""
from decimal import ROUND_HALF_UP, Decimal

from django.db import migrations

STATUS = {"printing": "printing", "printed": "printed", "qc_done": "qc_done", "cancelled": "cancelled"}
OUTCOMES = ("finished", "failed", "stopped")


def flat(rate):
    if rate is None:
        return {}
    return {"tariff_id": None, "effective_from": None,
            "slots": [{"start": "00:00", "end": "00:00", "rate_per_kwh": str(rate)}]}


def forwards(apps, schema_editor):
    Batch = apps.get_model("production", "PrintBatch")
    Run = apps.get_model("production", "PrintRun")
    Line = apps.get_model("production", "PrintRunLine")
    RunUsage = apps.get_model("production", "PrintRunSpoolUsage")
    Usage = apps.get_model("production", "BatchSpoolUsage")
    Part = apps.get_model("catalog", "ProductPart")
    with_parts = set(Part.objects.values_list("product_id", flat=True))
    batches = Batch.objects.filter(started_at__isnull=False, printer__isnull=False, status__in=STATUS)
    for batch in batches.exclude(pk__in=Run.objects.values("batch_id")).order_by("pk"):
        status = STATUS[batch.status]
        state = (batch.printer_report or {}).get("state")
        outcome = "" if status == "printing" else (state if state in OUTCOMES else "finished")
        if status == "cancelled":
            outcome = ""
        run = Run.objects.create(
            batch=batch, printer_id=batch.printer_id, status=status, outcome=outcome,
            started_at=batch.started_at, ended_at=batch.ended_at, job_name=batch.job_name, job_file=batch.job_file,
            slot_spools=batch.slot_spools or {}, printer_report=batch.printer_report or {}, wear_rate=batch.wear_rate,
            tariff=flat(batch.electricity_rate), filament_cost=batch.filament_cost,
            electricity_cost=batch.electricity_cost, wear_cost=batch.wear_cost, finished_by=batch.finished_by,
        )
        for usage in Usage.objects.filter(batch=batch):
            RunUsage.objects.create(run=run, spool_id=usage.spool_id, grams_used=usage.grams_used)
        if status in ("printed", "qc_done") and batch.product_id not in with_parts and batch.qty_planned:
            cost = batch.filament_cost + batch.electricity_cost + batch.wear_cost
            Line.objects.create(
                run=run, implicit=True, qty_printed=batch.qty_planned,
                qty_good=batch.qty_good if status == "qc_done" else 0,
                qty_rejected=batch.qty_rejected if status == "qc_done" else 0,
                cost=cost, unit_cost=(cost / batch.qty_planned).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
            )


def backwards(apps, schema_editor):
    pass  # the runs are kept: the batches still hold every figure they were made from


class Migration(migrations.Migration):
    dependencies = [
        ("production", "0006_print_runs"),
        ("catalog", "0005_product_parts"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
