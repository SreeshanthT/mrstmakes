"""Honeycomb wall art (docs/honeycomb.md, docs/05 "frame_size")."""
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
