"""Store tables (docs/05 "lithophane_quote"). Rules live in services.py."""
import uuid

from django.db import models
from django.db.models import Q

from apps.core.models import TimeStamped


class LithophaneQuote(TimeStamped):
    """One customer's quote: the photo, the instant estimate, then the exact price from the real slice.
    `token` is the only id a customer ever sees. Unpaid quotes are deleted with their files when they
    expire; an ordered quote's photo belongs to its lithophane unit (docs/05)."""

    class Status(models.TextChoices):
        AWAITING_UPLOAD = "awaiting_upload"
        SLICING = "slicing"
        READY = "ready"
        FAILED = "failed"
        EXPIRED = "expired"
        ORDERED = "ordered"

    token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    size = models.ForeignKey("catalog.LithophaneSize", on_delete=models.PROTECT, related_name="quotes")
    # a ready-made design instead of the customer's photo (P2.6): the order's product
    design = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.PROTECT,
                               related_name="design_quotes")
    params = models.JSONField(default=dict, blank=True)  # crop, brightness, contrast as the customer set them
    is_test = models.BooleanField(default=False)  # a staff test slice of a size: never served to customers
    photo_key = models.CharField(max_length=300, blank=True)
    preview_key = models.CharField(max_length=300, blank=True)
    stl_key = models.CharField(max_length=300, blank=True)
    sliced_3mf_key = models.CharField(max_length=300, blank=True)
    # the instant estimate, from what the browser measured
    est_volume_mm3 = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    est_detail_mm = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    est_grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    est_minutes = models.PositiveIntegerField(null=True, blank=True)
    est_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    # the exact figures, from the real slice
    final_grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    final_minutes = models.PositiveIntegerField(null=True, blank=True)
    final_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AWAITING_UPLOAD)
    failure_reason = models.CharField(max_length=500, blank=True)  # for staff and logs only
    consent_at = models.DateTimeField(null=True, blank=True)  # the customer agreed to us using the photo
    price_accepted_at = models.DateTimeField(null=True, blank=True)
    slice_started_at = models.DateTimeField(null=True, blank=True)  # the slicer worker began (not just queued)
    # the slicer profile versions of the exact slice: {"machine": id, "process": id, "filament": id}
    slice_profiles = models.JSONField(default=dict, blank=True)
    # the price steps as they were when the price was set (#334): the order page shows the Owner what it was sold at
    price_steps = models.JSONField(default=dict, blank=True)
    expires_at = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["status", "expires_at"], name="quote_status_expiry")]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["awaiting_upload", "slicing", "ready", "failed", "expired", "ordered"]),
                name="quote_status_valid"),
            models.CheckConstraint(
                condition=Q(est_volume_mm3__gte=0) | Q(est_volume_mm3__isnull=True),
                name="quote_est_volume_not_negative"),
            models.CheckConstraint(
                condition=Q(est_detail_mm__gte=0) | Q(est_detail_mm__isnull=True),
                name="quote_est_detail_not_negative"),
            models.CheckConstraint(
                condition=Q(est_grams__gte=0) | Q(est_grams__isnull=True),
                name="quote_est_grams_not_negative"),
            models.CheckConstraint(
                condition=Q(est_price__gte=0) | Q(est_price__isnull=True),
                name="quote_est_price_not_negative"),
            models.CheckConstraint(
                condition=Q(final_grams__gte=0) | Q(final_grams__isnull=True),
                name="quote_final_grams_not_negative"),
            models.CheckConstraint(
                condition=Q(final_price__gte=0) | Q(final_price__isnull=True),
                name="quote_final_price_not_negative"),
            models.CheckConstraint(
                condition=~Q(status__in=["ready", "ordered"])
                | Q(final_price__isnull=False, final_grams__isnull=False, final_minutes__isnull=False),
                name="quote_ready_has_final_figures"),
            models.CheckConstraint(
                condition=~Q(status="ordered") | Q(price_accepted_at__isnull=False, consent_at__isnull=False),
                name="quote_ordered_was_accepted"),
            models.CheckConstraint(
                condition=~Q(status="failed") | ~Q(failure_reason=""),
                name="quote_failed_has_reason"),
        ]

    def __str__(self):
        return f"Quote {self.token} ({self.status})"


class StoreShowcase(TimeStamped):
    """A card in the store home page's "More from the workshop" row (docs/05 "store_showcase"; #300): custom
    printables, product lines coming soon, and so on. The Owner keeps them in the admin panel. Made inactive,
    never deleted."""

    class Badge(models.TextChoices):
        NONE = "none"
        NEW = "new"
        COMING_SOON = "coming_soon"

    title = models.CharField(max_length=80)
    text = models.CharField(max_length=300, blank=True)
    # storage keys: never returned, links only
    image_key = models.CharField(max_length=300, blank=True)
    image_pending_key = models.CharField(max_length=300, blank=True)
    link = models.CharField(max_length=200, blank=True)  # a store path, e.g. /photo/honeycomb; empty = no link
    badge = models.CharField(max_length=12, choices=Badge.choices, default=Badge.NONE)
    sort = models.PositiveIntegerField(default=0)  # 1, 2, ... first; 0 = no position, after them
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(badge__in=["none", "new", "coming_soon"]),
                                   name="store_showcase_badge_valid"),
            # the same rule as the API: a path in this store only (no "//", "\\", spaces or other sites)
            models.CheckConstraint(condition=Q(link="") | (Q(link__regex=r"^/[A-Za-z0-9._~/?=&%#-]*$")
                                                           & ~Q(link__startswith="//")),
                                   name="store_showcase_link_is_a_store_path"),
        ]

    def __str__(self):
        return self.title
