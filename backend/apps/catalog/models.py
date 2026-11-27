from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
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

    class Connection(models.TextChoices):
        NONE = "none"
        BAMBU_LAN = "bambu_lan"  # Bambu Lab printer on the shop LAN, read by the printer bridge

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=80)
    model = models.CharField(max_length=80, blank=True)
    serial_no = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.FREE)
    avg_watts = models.PositiveIntegerField(default=100)
    # depreciation: (purchase_cost + parts_budget - resale_value) / life_hours is charged per print hour
    purchase_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    resale_value = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    parts_budget = models.DecimalField(max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    life_hours = models.PositiveIntegerField(default=5000, validators=[MinValueValidator(1)])
    active = models.BooleanField(default=True)
    # live connection through the shop's printer bridge (docs/02 "Printer bridge")
    connection = models.CharField(max_length=12, choices=Connection.choices, default=Connection.NONE)
    host = models.CharField(max_length=255, blank=True)  # LAN IP or host name
    access_code_enc = models.TextField(blank=True)  # Fernet token (catalog/secrets.py), never sent to staff

    COST_FIELDS = ("purchase_cost", "resale_value", "parts_budget", "life_hours")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["free", "busy", "maintenance"]), name="printer_status_valid"
            ),
            models.CheckConstraint(condition=models.Q(life_hours__gt=0), name="printer_life_hours_positive"),
            models.CheckConstraint(
                condition=models.Q(purchase_cost__gte=0, parts_budget__gte=0, resale_value__gte=0),
                name="printer_costs_not_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(resale_value__lte=models.F("purchase_cost") + models.F("parts_budget")),
                name="printer_resale_within_cost",
            ),
            models.CheckConstraint(
                condition=models.Q(connection__in=["none", "bambu_lan"]), name="printer_connection_valid"
            ),
            models.CheckConstraint(
                condition=models.Q(connection="none") | (~models.Q(host="") & ~models.Q(serial_no="")),
                name="printer_lan_needs_host_and_serial",
            ),
        ]

    def __str__(self):
        return self.code

    @staticmethod
    def cost_errors(purchase_cost, resale_value, parts_budget) -> dict:
        """The one cross-field rule, shared by the admin (clean) and the API serializer."""
        if None in (purchase_cost, resale_value, parts_budget):
            return {}
        if Decimal(resale_value) > Decimal(purchase_cost) + Decimal(parts_budget):
            return {"resale_value": ["Resale value cannot be more than the purchase cost plus the parts budget."]}
        return {}

    def clean(self):
        super().clean()
        errors = self.cost_errors(self.purchase_cost, self.resale_value, self.parts_budget)
        if errors:
            raise ValidationError(errors)

    def wear_rate_per_hour(self) -> Decimal:
        spend = Decimal(self.purchase_cost) + Decimal(self.parts_budget) - Decimal(self.resale_value)
        return (spend / Decimal(self.life_hours)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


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
