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
    # following a connected printer (docs/04 "Batches follow the printer")
    job_name = models.CharField(max_length=255, blank=True)  # the printer job linked to this batch
    job_file = models.CharField(max_length=255, blank=True)
    slot_spools = models.JSONField(default=dict, blank=True)  # {"<slicer filament number>": spool id}, set at start
    printer_report = models.JSONField(default=dict, blank=True)  # what the printer said at the end
    finished_by = models.CharField(max_length=8, blank=True)  # "manual" or "printer"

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


class Bridge(models.Model):
    """The program on the shop LAN that reads the printers and reports their state (printer-bridge/).
    Only a SHA-256 of its token is kept; `manage.py create_bridge` prints the token once."""

    name = models.CharField(max_length=80, unique=True)
    token_hash = models.CharField(max_length=64, unique=True)
    active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name

    # DRF reads these on request.user: a bridge is "signed in", but holds no staff permission
    is_authenticated = True
    is_active = True
    is_superuser = False

    def has_perm(self, perm, obj=None):
        return False

    def has_perms(self, perms, obj=None):
        return False


class PrinterLiveStatus(models.Model):
    """The latest report for one printer. Only the newest is kept (by the bridge's own report time)."""

    class State(models.TextChoices):
        IDLE = "idle"
        PREPARING = "preparing"
        PRINTING = "printing"
        PAUSED = "paused"
        FINISHED = "finished"
        FAILED = "failed"
        UNKNOWN = "unknown"

    printer = models.OneToOneField("catalog.Printer", on_delete=models.CASCADE, related_name="live_status")
    bridge = models.ForeignKey(Bridge, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    state = models.CharField(max_length=12, choices=State.choices, default=State.UNKNOWN)
    job_name = models.CharField(max_length=255, blank=True)
    job_file = models.CharField(max_length=255, blank=True)
    progress_pct = models.PositiveSmallIntegerField(null=True, blank=True)
    layer = models.PositiveIntegerField(null=True, blank=True)
    total_layers = models.PositiveIntegerField(null=True, blank=True)
    remaining_min = models.PositiveIntegerField(null=True, blank=True)
    nozzle_temp = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    bed_temp = models.DecimalField(max_digits=5, decimal_places=1, null=True, blank=True)
    error_code = models.CharField(max_length=40, blank=True)
    estimate_minutes = models.PositiveIntegerField(null=True, blank=True)  # from the sliced file
    estimate_grams = models.JSONField(default=dict, blank=True)  # {"<filament slot>": grams} from the sliced file
    reported_at = models.DateTimeField()  # the bridge's time of the report
    received_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(state__in=["idle", "preparing", "printing", "paused", "finished", "failed", "unknown"]),
                name="live_state_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(progress_pct__isnull=True) | models.Q(progress_pct__lte=100),
                name="live_progress_max_100",
            ),
        ]
