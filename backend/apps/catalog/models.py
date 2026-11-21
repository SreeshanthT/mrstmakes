from django.db import models

from apps.core.models import TimeStamped


class Product(TimeStamped):
    class Category(models.TextChoices):
        BRAIN_TOY = "brain-toy"
        DECOR = "decor"
        GADGET = "gadget"
        TOY = "toy"
        LITHOPHANE = "lithophane"

    class Tracking(models.TextChoices):
        BATCH = "batch"
        UNIT = "unit"

    sku = models.CharField(max_length=40, unique=True)
    name = models.CharField(max_length=160)
    category = models.CharField(max_length=20, choices=Category.choices)
    tracking_level = models.CharField(max_length=10, choices=Tracking.choices, default=Tracking.BATCH)
    base_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    stl_key = models.CharField(max_length=300, blank=True)  # S3 key
    weight_g = models.DecimalField(max_digits=8, decimal_places=2, default=0)
    print_minutes = models.PositiveIntegerField(default=0)
    reorder_level = models.PositiveIntegerField(default=0)  # dashboard says "print N more" below this; 0 = off
    active = models.BooleanField(default=True)
    deleted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(category__in=["brain-toy", "decor", "gadget", "toy", "lithophane"]),
                name="product_category_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(tracking_level__in=["batch", "unit"]), name="product_tracking_valid"
            ),
        ]

    def __str__(self):
        return f"{self.sku} {self.name}"


class Printer(TimeStamped):
    class Status(models.TextChoices):
        FREE = "free"
        BUSY = "busy"
        MAINTENANCE = "maintenance"

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=80)
    model = models.CharField(max_length=80, blank=True)
    serial_no = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.FREE)
    avg_watts = models.PositiveIntegerField(default=100)
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["free", "busy", "maintenance"]), name="printer_status_valid"
            )
        ]

    def __str__(self):
        return self.code


class FilamentSpool(TimeStamped):
    material = models.CharField(max_length=30)
    colour = models.CharField(max_length=40)
    brand = models.CharField(max_length=60, blank=True)
    grams_initial = models.DecimalField(max_digits=8, decimal_places=2)
    grams_left = models.DecimalField(max_digits=8, decimal_places=2)
    cost_per_kg = models.DecimalField(max_digits=12, decimal_places=2)
    opened_at = models.DateField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(grams_left__gte=0), name="spool_grams_left_nonneg")
        ]

    def __str__(self):
        return f"{self.material} {self.colour} #{self.pk}"
