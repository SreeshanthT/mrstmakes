"""Honeycomb wall art (docs/honeycomb.md, docs/05 "frame_size", "honeycomb_quote")."""
import uuid
from decimal import Decimal

from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TimeStamped


class FrameSize(TimeStamped):
    """A frame the store offers. Sizes are data (no code for a new one), made inactive, never deleted. The art
    size is entered as a portrait; landscape swaps it (engine.make_spec). There is no fixed price: each piece is
    priced from its photo (estimate, then slice); `addon_price` is an optional extra such as a hanging kit."""

    class Shape(models.TextChoices):
        RECT = "rect", "Rectangle"
        HEXAGON = "hexagon", "Hexagon"
        CIRCLE = "circle", "Circle / oval"

    name = models.CharField(max_length=60)  # shown to customers, e.g. "Medium"
    shape = models.CharField(max_length=10, choices=Shape.choices, default=Shape.RECT)
    art_width_mm = models.DecimalField(max_digits=5, decimal_places=1)
    art_height_mm = models.DecimalField(max_digits=5, decimal_places=1)
    frame_width_mm = models.DecimalField(max_digits=4, decimal_places=1, default=Decimal("12.0"))
    allow_portrait = models.BooleanField(default=True)
    allow_landscape = models.BooleanField(default=True)
    addon_name = models.CharField(max_length=80, blank=True)
    addon_price = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="frame_sizes")
    process_profile = models.ForeignKey("production.SlicerProfile", null=True, blank=True,
                                        on_delete=models.PROTECT, related_name="+")
    filament_profile = models.ForeignKey("production.SlicerProfile", null=True, blank=True,
                                         on_delete=models.PROTECT, related_name="+")
    active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), "shape", name="frame_size_name_unique_per_shape"),
            models.CheckConstraint(condition=models.Q(shape__in=["rect", "hexagon", "circle"]),
                                   name="frame_size_shape_valid"),
            models.CheckConstraint(condition=models.Q(art_width_mm__gte=60, art_width_mm__lte=480,
                                                      art_height_mm__gte=60, art_height_mm__lte=480),
                                   name="frame_size_art_range"),
            models.CheckConstraint(condition=models.Q(frame_width_mm__gte=9, frame_width_mm__lte=30),
                                   name="frame_size_frame_range"),
            models.CheckConstraint(condition=models.Q(addon_price__gte=0), name="frame_size_addon_not_negative"),
        ]

    @property
    def is_round(self) -> bool:
        """Equal sides: portrait and landscape are the same piece."""
        return abs(self.art_width_mm - self.art_height_mm) < Decimal("0.5")

    def orientations(self) -> list[str]:
        if self.is_round:
            return ["portrait"]
        return [o for o, ok in (("portrait", self.allow_portrait), ("landscape", self.allow_landscape)) if ok]

    def spec(self, orient: str = "portrait") -> dict:
        from . import engine

        return engine.make_spec(self.shape, float(self.art_width_mm), float(self.art_height_mm),
                                float(self.frame_width_mm), orient, label=self.name, key=self.pk)

    def __str__(self):
        return f"{self.name} ({self.get_shape_display().lower()})"


class HoneycombQuote(TimeStamped):
    """One customer's honeycomb piece from photo upload to order (docs/05 "honeycomb_quote"). `token` is the only
    id a customer ever sees. A quote never ordered is purged with every file made from the photo once it expires
    (HONEYCOMB_QUOTE_KEEP_HOURS); an ordered quote's files belong to its unit."""

    class Status(models.TextChoices):
        AWAITING_UPLOAD = "awaiting_upload"
        PREPARING = "preparing"  # the person is cut out on the honeycomb worker
        READY = "ready"  # the prepared image is there: the customer designs the piece
        PRICING = "pricing"  # the parts are built and sliced for the exact price (#247)
        PRICED = "priced"
        ORDERED = "ordered"
        FAILED = "failed"
        EXPIRED = "expired"

    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AWAITING_UPLOAD)
    consent_at = models.DateTimeField(null=True, blank=True)  # the customer agreed to us using the photo
    # storage keys: never returned, links only
    photo_key = models.CharField(max_length=300, blank=True)
    prepared_key = models.CharField(max_length=300, blank=True)  # LA PNG: tone and subject mask
    client_preview_key = models.CharField(max_length=300, blank=True)  # the canvas the customer saw (#247)
    stl_zip_key = models.CharField(max_length=300, blank=True)
    sliced_keys = models.JSONField(default=dict, blank=True)  # {part file name: sliced .3mf key}
    # the piece as priced: frame, its spec snapshot, the cleaned settings (#246, #247)
    frame = models.ForeignKey(FrameSize, null=True, blank=True, on_delete=models.PROTECT, related_name="quotes")
    frame_spec = models.JSONField(default=dict, blank=True)
    settings = models.JSONField(default=dict, blank=True)
    est_grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    est_minutes = models.PositiveIntegerField(null=True, blank=True)
    est_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    final_grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    final_minutes = models.PositiveIntegerField(null=True, blank=True)
    final_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    price_accepted_at = models.DateTimeField(null=True, blank=True)
    slice_profiles = models.JSONField(default=dict, blank=True)
    failure_reason = models.CharField(max_length=500, blank=True)  # for staff and logs only
    prepare_started_at = models.DateTimeField(null=True, blank=True)  # the worker began (not just queued)
    price_started_at = models.DateTimeField(null=True, blank=True)  # a final price was asked for (#247)
    is_test = models.BooleanField(default=False)  # a staff test slice of a frame: never served to customers
    expires_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["status", "expires_at"], name="hc_quote_status_expiry")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["awaiting_upload", "preparing", "ready", "pricing", "priced",
                                               "ordered", "failed", "expired"]),
                name="hc_quote_status_valid"),
            models.CheckConstraint(
                condition=~models.Q(status="priced") | models.Q(final_price__isnull=False),
                name="hc_quote_priced_has_price"),
        ]

    def __str__(self):
        return f"Honeycomb quote {self.token} ({self.status})"


class HoneycombUnit(TimeStamped):
    """One honeycomb piece to print (docs/05 "honeycomb_unit"): its own copies of the photo, previews and print
    files under honeycomb/<unit_code>/, so each follows one retention rule. A web unit is `built` at once (it takes
    over its quote's parts and sliced files); without print files it waits for a build."""

    class Status(models.TextChoices):
        AWAITING_BUILD = "awaiting_build"
        BUILT = "built"
        PRINTING = "printing"
        DONE = "done"
        CANCELLED = "cancelled"

    order_item = models.ForeignKey("sales.OrderItem", on_delete=models.PROTECT, related_name="honeycomb_units")
    unit_code = models.CharField(max_length=20, unique=True)
    quote = models.ForeignKey(HoneycombQuote, null=True, blank=True, on_delete=models.SET_NULL, related_name="units")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AWAITING_BUILD)
    frame_spec = models.JSONField(default=dict, blank=True)
    settings = models.JSONField(default=dict, blank=True)
    build_stats = models.JSONField(default=dict, blank=True)
    slice_profiles = models.JSONField(default=dict, blank=True)
    consent_at = models.DateTimeField(null=True, blank=True)
    # storage keys: never returned, links only
    photo_key = models.CharField(max_length=300, blank=True)
    prepared_key = models.CharField(max_length=300, blank=True)
    client_preview_key = models.CharField(max_length=300, blank=True)
    final_preview_key = models.CharField(max_length=300, blank=True)
    stl_zip_key = models.CharField(max_length=300, blank=True)
    sliced_keys = models.JSONField(default=dict, blank=True)
    photo_deleted_at = models.DateTimeField(null=True, blank=True)
    legacy_number = models.CharField(max_length=30, null=True, blank=True, unique=True)  # the old app's HC-… (#252)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["awaiting_build", "built", "printing", "done", "cancelled"]),
                name="hc_unit_status_valid"),
        ]

    def __str__(self):
        return self.unit_code
