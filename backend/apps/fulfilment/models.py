from django.db import models

from apps.core.models import TimeStamped


class Shipment(TimeStamped):
    class Status(models.TextChoices):
        CREATED = "created"
        PICKED_UP = "picked_up"
        IN_TRANSIT = "in_transit"
        DELIVERED = "delivered"
        RTO = "rto"
        LOST = "lost"

    order = models.ForeignKey("sales.SalesOrder", on_delete=models.PROTECT, related_name="shipments")
    carrier = models.CharField(max_length=60, blank=True)
    awb = models.CharField(max_length=60, unique=True)
    label_key = models.CharField(max_length=300, blank=True)  # S3 key
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.CREATED)
    shipped_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        permissions = [("mark_return_shipment", "Can mark a shipment as returned"),
                       ("restock_shipment", "Can restock returned items")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["created", "picked_up", "in_transit", "delivered", "rto", "lost"]),
                name="shipment_status_valid",
            )
        ]


class ShipmentEvent(models.Model):
    """Append-only carrier tracking events."""

    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=40)
    location = models.CharField(max_length=120, blank=True)
    occurred_at = models.DateTimeField()
    raw_json = models.JSONField(default=dict, blank=True)


class LithophaneUnit(TimeStamped):
    class Status(models.TextChoices):
        AWAITING_PHOTO = "awaiting_photo"
        PREVIEW_SENT = "preview_sent"
        APPROVED = "approved"
        PRINTING = "printing"
        QC_DONE = "qc_done"
        REJECTED = "rejected"

    order_item = models.ForeignKey("sales.OrderItem", on_delete=models.PROTECT, related_name="lithophane_units")
    unit_code = models.CharField(max_length=20, unique=True)
    photo_key = models.CharField(max_length=300, blank=True)  # S3 key
    consent_at = models.DateTimeField(null=True, blank=True)
    size = models.CharField(max_length=20, blank=True)
    preview_key = models.CharField(max_length=300, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.AWAITING_PHOTO)
    batch = models.ForeignKey(
        "production.PrintBatch", null=True, blank=True, on_delete=models.SET_NULL, related_name="lithophane_units"
    )
    photo_deleted_at = models.DateTimeField(null=True, blank=True)
    # a unit ordered on the website: its quote (model, sliced file) and how the customer set it up
    quote = models.ForeignKey("store.LithophaneQuote", null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="units")
    params = models.JSONField(default=dict, blank=True)
    # a web unit's own copy of the sliced print file, named after the unit; deleted with the photo
    print_file_key = models.CharField(max_length=300, blank=True)
    # the slicer profile versions its print file was sliced with (from the quote)
    slice_profiles = models.JSONField(default=dict, blank=True)

    class Meta:
        permissions = [("upload_lithophane", "Can upload lithophane photos and previews"),
                       ("approve_lithophane", "Can record a customer's lithophane approval"),
                       ("reject_lithophane", "Can reject a lithophane unit after QC")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    status__in=["awaiting_photo", "preview_sent", "approved", "printing", "qc_done", "rejected"]
                ),
                name="lithophane_status_valid",
            ),
            # Printing (or later) needs an approval time.
            models.CheckConstraint(
                condition=~models.Q(status__in=["approved", "printing", "qc_done"])
                | models.Q(approved_at__isnull=False),
                name="lithophane_approved_before_print",
            ),
        ]
