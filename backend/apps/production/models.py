from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from apps.core.models import TimeStamped


class PrintBatch(TimeStamped):
    class Status(models.TextChoices):
        PLANNED = "planned"
        IN_PROGRESS = "in_progress"  # printed in runs (PrintRun) on its assigned printers
        CLOSED = "closed"  # complete products in stock
        CANCELLED = "cancelled"

    batch_no = models.CharField(max_length=30, unique=True)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="batches")
    qty_planned = models.PositiveIntegerField()
    qty_good = models.PositiveIntegerField(default=0)
    qty_rejected = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PLANNED)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    # set when the batch closes: product cost + waste per product (docs/05), for the price; a lithophane
    # batch leaves it empty (its cost per good unit is the batch cost / good units)
    cost_per_good_unit = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    class Meta:
        permissions = [("run_printbatch", "Can start, finish and cancel print batches"),
                       ("qc_printbatch", "Can record QC for print batches")]
        indexes = [models.Index(fields=["status"], name="batch_status_idx")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["planned", "in_progress", "closed", "cancelled"]),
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


class PrinterAssignment(models.Model):
    """The batch a printer works for: each print on it becomes a run of that batch (docs/04). One batch
    per printer; a batch can have several printers."""

    printer = models.OneToOneField("catalog.Printer", on_delete=models.CASCADE, related_name="assignment")
    batch = models.ForeignKey(PrintBatch, on_delete=models.CASCADE, related_name="assignments")
    slot_spools = models.JSONField(default=dict, blank=True)  # {"<slicer filament number>": spool id}
    assigned_at = models.DateTimeField(default=timezone.now)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")

    def __str__(self):
        return f"{self.printer} for {self.batch}"


class PrintRun(TimeStamped):
    """One print on one printer for one batch, from the bridge's reports or by hand (docs/05)."""

    class Status(models.TextChoices):
        PRINTING = "printing"
        NEEDS_REVIEW = "needs_review"
        PRINTED = "printed"
        QC_DONE = "qc_done"
        CANCELLED = "cancelled"

    class Outcome(models.TextChoices):
        NONE = ""
        FINISHED = "finished"
        FAILED = "failed"
        STOPPED = "stopped"

    batch = models.ForeignKey(PrintBatch, on_delete=models.PROTECT, related_name="runs")
    printer = models.ForeignKey("catalog.Printer", on_delete=models.PROTECT, related_name="runs")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PRINTING)
    outcome = models.CharField(max_length=8, choices=Outcome.choices, default=Outcome.NONE, blank=True)
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    job_name = models.CharField(max_length=255, blank=True)
    job_file = models.CharField(max_length=255, blank=True)
    plate = models.PositiveIntegerField(null=True, blank=True)
    slot_spools = models.JSONField(default=dict, blank=True)  # copied from the assignment at start
    # column and API name "objects" (docs/05, 06): serializers map it with source="objects_on_plate", since
    # a field called "objects" would hide the model manager
    objects_on_plate = models.JSONField(default=list, blank=True, db_column="objects")  # [{"id", "name", "skipped"}]
    printer_report = models.JSONField(default=dict, blank=True)
    wear_rate = models.DecimalField(max_digits=16, decimal_places=4, null=True, blank=True)  # per hour, at start
    tariff = models.JSONField(default=dict, blank=True)  # core.tariff.tariff_snapshot at start
    filament_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    electricity_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    wear_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    finished_by = models.CharField(max_length=8, blank=True)  # "manual" or "printer"

    class Meta:
        indexes = [models.Index(fields=["status", "printer"]), models.Index(fields=["batch", "started_at"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["printing", "needs_review", "printed", "qc_done", "cancelled"]),
                name="run_status_valid",
            ),
            models.CheckConstraint(condition=models.Q(outcome__in=["", "finished", "failed", "stopped"]),
                                   name="run_outcome_valid"),
            models.CheckConstraint(
                condition=models.Q(ended_at__isnull=True) | models.Q(ended_at__gte=models.F("started_at")),
                name="run_end_after_start",
            ),
            models.CheckConstraint(
                condition=models.Q(filament_cost__gte=0, electricity_cost__gte=0, wear_cost__gte=0),
                name="run_costs_not_negative",
            ),
            models.CheckConstraint(condition=~models.Q(status="printing") | models.Q(outcome=""),
                                   name="run_printing_has_no_outcome"),
            # one running print per printer: a bridge job and a manual run are never both counted
            models.UniqueConstraint(fields=["printer"], condition=models.Q(status="printing"),
                                    name="one_printing_run_per_printer"),
        ]

    def __str__(self):
        return f"{self.batch} run {self.pk} on {self.printer}"


class PrintRunLine(models.Model):
    """The pieces of one part on a run's plate. `implicit` is a product without parts (the whole
    product); otherwise `part` is empty until the object name is matched or resolved."""

    run = models.ForeignKey(PrintRun, on_delete=models.CASCADE, related_name="lines")
    part = models.ForeignKey("catalog.ProductPart", on_delete=models.PROTECT, related_name="run_lines", null=True,
                             blank=True)
    implicit = models.BooleanField(default=False)
    object_name = models.CharField(max_length=255, blank=True)
    qty_printed = models.PositiveIntegerField(default=0)  # pieces on the plate, skipped ones included
    qty_skipped = models.PositiveIntegerField(default=0)
    qty_good = models.PositiveIntegerField(default=0)
    qty_rejected = models.PositiveIntegerField(default=0)
    cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(qty_skipped__lte=models.F("qty_printed")),
                                   name="line_skipped_within_printed"),
            models.CheckConstraint(
                condition=models.Q(
                    qty_good__lte=models.F("qty_printed") - models.F("qty_skipped") - models.F("qty_rejected")),
                name="line_qc_within_printed",
            ),
            models.CheckConstraint(condition=models.Q(implicit=False) | models.Q(part__isnull=True),
                                   name="line_implicit_has_no_part"),
            models.CheckConstraint(condition=models.Q(cost__gte=0, unit_cost__gte=0), name="line_costs_not_negative"),
        ]

    def __str__(self):
        return f"{self.object_name or self.part} x{self.qty_printed}"


class PrintRunSpoolUsage(models.Model):
    run = models.ForeignKey(PrintRun, on_delete=models.CASCADE, related_name="usages")
    spool = models.ForeignKey("catalog.FilamentSpool", on_delete=models.PROTECT, related_name="run_usages")
    grams_used = models.DecimalField(max_digits=8, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["run", "spool"], name="run_usage_unique_run_spool"),
            models.CheckConstraint(condition=models.Q(grams_used__gt=0), name="run_usage_grams_positive"),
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
    # the plate's objects from the sliced file, [{"id", "name"}]; null until the bridge has read it (P1.8).
    # Column "objects", as docs/05; the field name keeps the model manager free
    objects_on_plate = models.JSONField(null=True, blank=True, default=None, db_column="objects")
    skipped_objects = models.JSONField(default=list, blank=True)  # ids skipped on the printer or in the file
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


class SlicerProfile(TimeStamped):
    """A named slicer preset (machine, process or filament) that slicing uses (docs/05 "slicer_profile").
    It starts from a flattened base preset in production/slicer_profiles/; every edit saves a new
    SlicerProfileVersion and points `current` at it, so what was sliced before keeps its own settings."""

    class Kind(models.TextChoices):
        MACHINE = "machine"
        PROCESS = "process"
        FILAMENT = "filament"

    name = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    base_preset = models.CharField(max_length=100)  # a file name in production/slicer_profiles/
    active = models.BooleanField(default=True)
    current = models.ForeignKey("SlicerProfileVersion", null=True, blank=True, on_delete=models.PROTECT,
                                related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(kind__in=["machine", "process", "filament"]),
                                   name="slicer_profile_kind_valid"),
            models.UniqueConstraint(Lower("name"), name="slicer_profile_name_unique_any_case"),
        ]

    def __str__(self):
        return self.name


class VersionQuerySet(models.QuerySet):
    """Bulk writes would skip the rule on save()/delete(): refuse them too."""

    def update(self, **kwargs):
        raise ValueError("A slicer profile version is never changed; save a new version instead.")

    def delete(self):
        raise ValueError("A slicer profile version is never deleted.")

    def bulk_update(self, *args, **kwargs):
        raise ValueError("A slicer profile version is never changed; save a new version instead.")


class SlicerProfileVersion(models.Model):
    """One saved state of a profile. Never changed or deleted: quotes, design slices and units record the
    version ids they were sliced with."""

    profile = models.ForeignKey(SlicerProfile, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    # before `settings`, which shadows django.conf.settings in this class body
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    overrides = models.JSONField(default=dict, blank=True)  # only the keys changed from the base preset
    settings = models.JSONField()  # the merged preset the slicer CLI gets
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    objects = VersionQuerySet.as_manager()

    class Meta:
        ordering = ["profile_id", "number"]
        constraints = [
            models.UniqueConstraint(fields=["profile", "number"], name="slicer_profile_version_number_unique"),
            models.CheckConstraint(condition=models.Q(number__gte=1), name="slicer_profile_version_number_valid"),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise ValueError("A slicer profile version is never changed; save a new version instead.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("A slicer profile version is never deleted.")

    def __str__(self):
        return f"{self.profile.name} v{self.number}"


class SlicerProfileImport(TimeStamped):
    """A Bambu Studio user preset uploaded to become a profile. Its `inherits` chain is resolved against the
    slicer's system presets on the slicer worker (profiles.run_import; docs/05 "slicer_profile_import")."""

    class Status(models.TextChoices):
        PENDING = "pending"
        DONE = "done"
        FAILED = "failed"

    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=SlicerProfile.Kind.choices)
    preset = models.JSONField()  # the uploaded file as it was
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    failure_reason = models.CharField(max_length=500, blank=True)
    dropped_keys = models.JSONField(default=list, blank=True)  # [{"key", "reason"}] left out of the profile
    profile = models.ForeignKey(SlicerProfile, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(status__in=["pending", "done", "failed"]),
                                   name="slicer_import_status_valid"),
            models.CheckConstraint(condition=models.Q(kind__in=["machine", "process", "filament"]),
                                   name="slicer_import_kind_valid"),
        ]

    def __str__(self):
        return f"Import {self.name} ({self.status})"
