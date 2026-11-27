from django.db import models

from apps.core.models import TimeStamped


class PrintBatch(TimeStamped):
    class Status(models.TextChoices):
        PLANNED = "planned"
        PRINTING = "printing"
        PRINTED = "printed"
        QC_DONE = "qc_done"
        CANCELLED = "cancelled"

    batch_no = models.CharField(max_length=30, unique=True)
    printer = models.ForeignKey("catalog.Printer", on_delete=models.PROTECT, related_name="batches")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="batches")
    qty_planned = models.PositiveIntegerField()
    qty_good = models.PositiveIntegerField(default=0)
    qty_rejected = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PLANNED)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    electricity_rate = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    filament_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    electricity_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    wear_rate = models.DecimalField(max_digits=16, decimal_places=4, null=True, blank=True)  # per hour, at start
    wear_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        permissions = [("run_printbatch", "Can start, finish and cancel print batches"),
                       ("qc_printbatch", "Can record QC for print batches")]
        indexes = [models.Index(fields=["status", "printer"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["planned", "printing", "printed", "qc_done", "cancelled"]),
                name="batch_status_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(started_at__isnull=True)
                | models.Q(ended_at__isnull=True)
                | models.Q(ended_at__gte=models.F("started_at")),
                name="batch_end_after_start",
            ),
            models.CheckConstraint(condition=models.Q(qty_planned__gt=0), name="batch_qty_planned_positive"),
        ]

    def __str__(self):
        return self.batch_no


class BatchSpoolUsage(models.Model):
    batch = models.ForeignKey(PrintBatch, on_delete=models.CASCADE, related_name="usages")
    spool = models.ForeignKey("catalog.FilamentSpool", on_delete=models.PROTECT, related_name="usages")
    grams_used = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["batch", "spool"], name="usage_unique_batch_spool"),
            models.CheckConstraint(condition=models.Q(grams_used__gt=0), name="usage_grams_positive"),
        ]
