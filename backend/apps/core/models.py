from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models


class TimeStamped(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Setting(TimeStamped):
    """Key/value settings. Keys in core.services.DEFAULTS are Owner-editable (PATCH /settings/); other
    keys are system rows written by jobs (e.g. ledger_check_last) and are neither listed nor editable."""

    key = models.CharField(max_length=80, unique=True)
    value = models.TextField()
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        # the one permission for every cost figure (batch costs, lot unit costs, printer costs, stock value)
        permissions = [("view_costs", "Can see cost figures")]

    def __str__(self):
        return self.key


class ElectricityTariff(TimeStamped):
    """Electricity rates by time of day, in force from `effective_from` (IST) until the next tariff
    (docs/05). A tariff that has started is never edited; a rate change is a new tariff."""

    effective_from = models.DateField(unique=True)
    note = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-effective_from"]

    def __str__(self):
        return f"Tariff from {self.effective_from}"


class TariffSlot(models.Model):
    """Part of the day at one rate, in IST. May cross midnight (22:00 to 06:00); a tariff's only slot
    with start = end is the whole day. The slots of a tariff cover 24 hours (core/tariff.py)."""

    tariff = models.ForeignKey(ElectricityTariff, on_delete=models.CASCADE, related_name="slots")
    start_time = models.TimeField()
    end_time = models.TimeField()
    rate_per_kwh = models.DecimalField(max_digits=8, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        ordering = ["start_time"]
        constraints = [models.CheckConstraint(condition=models.Q(rate_per_kwh__gte=0), name="tariff_rate_not_negative")]

    def __str__(self):
        return f"{self.start_time:%H:%M}-{self.end_time:%H:%M} at {self.rate_per_kwh}"


class AuditLog(models.Model):
    """Append-only. Written by services, never edited."""

    class Action(models.TextChoices):
        CREATE = "create"
        UPDATE = "update"
        DELETE = "delete"
        LOGIN = "login"
        ADJUST_STOCK = "adjust_stock"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    action = models.CharField(max_length=20, choices=Action.choices)
    table_name = models.CharField(max_length=60)
    row_id = models.CharField(max_length=40)
    before_json = models.JSONField(default=dict, blank=True)
    after_json = models.JSONField(default=dict, blank=True)
    occurred_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [models.Index(fields=["table_name", "row_id"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(action__in=["create", "update", "delete", "login", "adjust_stock"]),
                name="audit_action_valid",
            )
        ]


class SyncEvent(TimeStamped):
    """Raw inbound message from a marketplace or carrier; makes imports idempotent."""

    class Status(models.TextChoices):
        RECEIVED = "received"
        APPLIED = "applied"
        FAILED = "failed"

    source = models.CharField(max_length=30)
    external_id = models.CharField(max_length=120)
    payload_json = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.RECEIVED)
    error = models.TextField(blank=True)
    received_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source", "external_id"], name="sync_event_unique"),
            models.CheckConstraint(
                condition=models.Q(status__in=["received", "applied", "failed"]),
                name="sync_event_status_valid",
            ),
        ]


class IdempotencyKey(models.Model):
    """The stored 2xx response of an action called with an Idempotency-Key header (kept 24 hours)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=100)
    method = models.CharField(max_length=10)
    path = models.CharField(max_length=300)
    request_hash = models.CharField(max_length=64)  # sha256 of method, path, query and body
    # Empty while the first call is still running (the key is claimed before the action runs).
    response_status = models.PositiveSmallIntegerField(null=True, blank=True)
    response_body = models.JSONField(null=True, blank=True)
    response_headers = models.JSONField(default=dict, blank=True)  # e.g. Location
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="idempotency_key_unique_per_user")]
