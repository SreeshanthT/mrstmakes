from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import TimeStamped


class StockLot(TimeStamped):
    """Cached totals. Never edited directly: change it through inventory.services."""

    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="lots")
    batch = models.ForeignKey(
        "production.PrintBatch", null=True, blank=True, on_delete=models.PROTECT, related_name="lots"
    )
    on_hand = models.IntegerField(default=0)
    reserved = models.IntegerField(default=0)
    location = models.CharField(max_length=60, blank=True)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        permissions = [("adjust_stocklot", "Can adjust stock lot counts")]
        indexes = [models.Index(fields=["product"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(on_hand__gte=0), name="lot_on_hand_nonneg"),
            models.CheckConstraint(condition=models.Q(reserved__gte=0), name="lot_reserved_nonneg"),
            models.CheckConstraint(
                condition=models.Q(reserved__lte=models.F("on_hand")), name="lot_reserved_le_on_hand"
            ),
        ]

    @property
    def available(self) -> int:
        return self.on_hand - self.reserved


class StockMovement(models.Model):
    """Append-only ledger. A lot's numbers can always be rebuilt from these rows."""

    class Type(models.TextChoices):
        BATCH_IN = "batch_in"
        RESERVE = "reserve"
        RELEASE = "release"
        SHIP_OUT = "ship_out"
        RETURN_IN = "return_in"
        ADJUST = "adjust"

    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name="movements")
    movement_type = models.CharField(max_length=10, choices=Type.choices)
    qty = models.IntegerField()  # signed for adjust, positive for the rest
    order_item = models.ForeignKey(
        "sales.OrderItem", null=True, blank=True, on_delete=models.PROTECT, related_name="movements"
    )
    reason = models.CharField(max_length=200, blank=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["lot", "occurred_at"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(
                    movement_type__in=["batch_in", "reserve", "release", "ship_out", "return_in", "adjust"]
                ),
                name="movement_type_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(movement_type="adjust") | models.Q(qty__gt=0), name="movement_qty_positive"
            ),
        ]


class StockReservation(TimeStamped):
    class Status(models.TextChoices):
        ACTIVE = "active"
        SHIPPED = "shipped"
        RELEASED = "released"

    order_item = models.ForeignKey("sales.OrderItem", on_delete=models.PROTECT, related_name="reservations")
    lot = models.ForeignKey(StockLot, on_delete=models.PROTECT, related_name="reservations")
    qty = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["active", "shipped", "released"]), name="reservation_status_valid"
            )
        ]


class PartStockLot(TimeStamped):
    """Good parts left over when a batch closes, for the next batch of the same product (docs/05, P1.8).
    Apart from StockLot: parts are never sellable stock and orders never reserve them. Cached total:
    changed only through inventory.services."""

    part = models.ForeignKey("catalog.ProductPart", on_delete=models.PROTECT, related_name="stock_lots")
    batch = models.ForeignKey("production.PrintBatch", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="part_lots")
    on_hand = models.IntegerField(default=0)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    class Meta:
        permissions = [("adjust_partstocklot", "Can scrap or adjust parts stock")]
        indexes = [models.Index(fields=["part"])]
        constraints = [models.CheckConstraint(condition=models.Q(on_hand__gte=0), name="part_lot_on_hand_nonneg")]


class PartStockMovement(models.Model):
    """Append-only ledger of a parts lot."""

    class Type(models.TextChoices):
        PARTS_IN = "parts_in"
        PARTS_USED = "parts_used"
        SCRAP = "scrap"
        ADJUST = "adjust"

    lot = models.ForeignKey(PartStockLot, on_delete=models.PROTECT, related_name="movements")
    movement_type = models.CharField(max_length=10, choices=Type.choices)
    qty = models.IntegerField()  # signed for adjust, positive for the rest
    batch = models.ForeignKey("production.PrintBatch", null=True, blank=True, on_delete=models.PROTECT,
                              related_name="+")
    reason = models.CharField(max_length=200, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                              related_name="+")
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        indexes = [models.Index(fields=["lot", "occurred_at"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(movement_type__in=["parts_in", "parts_used", "scrap", "adjust"]),
                                   name="part_movement_type_valid"),
            models.CheckConstraint(condition=models.Q(movement_type="adjust") | models.Q(qty__gt=0),
                                   name="part_movement_qty_positive"),
        ]
