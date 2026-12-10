from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import TimeStamped


class Product(TimeStamped):
    class Category(models.TextChoices):
        BRAIN_TOY = "brain-toy"
        DECOR = "decor"
        GADGET = "gadget"
        TOY = "toy"
        LITHOPHANE = "lithophane"
        HONEYCOMB = "honeycomb"  # honeycomb wall art (apps.honeycomb), one unit per piece
        ACCESSORY = "accessory"  # sold with another piece or on its own, e.g. a honeycomb's desk stand (#335)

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
    # a ready-made lithophane design (docs/05 "Ready-made designs"): its artwork, and whether the store shows it
    # database defaults too, so a row written without these columns (an older migration state) still saves
    is_design = models.BooleanField(default=False, db_default=False)
    design_image_key = models.CharField(max_length=300, blank=True, db_default="")  # never returned; links only
    # an artwork asked for but not confirmed yet: the shown image stays until the new file is really there
    design_image_pending_key = models.CharField(max_length=300, blank=True, db_default="")
    store_published = models.BooleanField(default=False, db_default=False)
    store_description = models.CharField(max_length=1000, blank=True, db_default="")
    # the store home page's "Trending" row: designs the Owner picks; a position orders them (1 first; 0 = none,
    # shown after the numbered ones)
    store_featured = models.BooleanField(default=False, db_default=False)
    store_sort = models.PositiveIntegerField(default=0, db_default=0)
    # shown with the product (#335): a short list of {"label", "value"}, e.g. Size, Colour, Material
    specs = models.JSONField(default=list, blank=True)
    # how it is printed (#335), kept with the product so every reprint starts from it
    process_profile = models.ForeignKey("production.SlicerProfile", null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+")
    filament_profile = models.ForeignKey("production.SlicerProfile", null=True, blank=True,
                                         on_delete=models.PROTECT, related_name="+")
    filament_material = models.CharField(max_length=40, blank=True, default="")
    filament_colour = models.CharField(max_length=40, blank=True, default="")
    units_per_plate = models.PositiveIntegerField(default=1)
    # the sliced Bambu file its grams and minutes per unit were read from; never returned, links only
    sliced_3mf_key = models.CharField(max_length=300, blank=True, default="")
    # that file's totals for one plate, so the figures per unit follow a change of units_per_plate
    plate_grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    plate_minutes = models.PositiveIntegerField(null=True, blank=True)
    # uploads asked for but not confirmed yet (the two-step upload)
    stl_pending_key = models.CharField(max_length=300, blank=True, default="")
    sliced_pending_key = models.CharField(max_length=300, blank=True, default="")
    # the shop (#338): the price on the store (MRP, GST included) the Owner sets, and whether it is listed there.
    # Listed needs a price, a photo and batch tracking (apps/catalog/shop.py)
    store_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    shop_published = models.BooleanField(default=False)

    class Meta:
        permissions = [("price_product", "Can set the store price and list a product in the shop")]
        constraints = [
            models.CheckConstraint(condition=models.Q(shop_published=False) | models.Q(store_price__gt=0),
                                   name="product_shop_needs_price"),
            models.CheckConstraint(condition=models.Q(store_price__isnull=True) | models.Q(store_price__gt=0),
                                   name="product_store_price_positive"),
            models.CheckConstraint(
                condition=models.Q(is_design=False) | models.Q(category="lithophane", tracking_level="unit"),
                name="product_design_is_lithophane",
            ),
            models.CheckConstraint(
                condition=models.Q(store_published=False) | models.Q(is_design=True),
                name="product_published_is_design",
            ),
            models.CheckConstraint(
                condition=models.Q(store_featured=False) | models.Q(store_published=True),
                name="product_featured_is_published",
            ),
            models.CheckConstraint(
                condition=models.Q(category__in=["brain-toy", "decor", "gadget", "toy", "lithophane", "honeycomb",
                                                  "accessory"]),
                name="product_category_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(tracking_level__in=["batch", "unit"]), name="product_tracking_valid"
            ),
            models.CheckConstraint(condition=models.Q(units_per_plate__gte=1), name="product_units_per_plate_valid"),
        ]

    def __str__(self):
        return f"{self.sku} {self.name}"



class ProductImage(TimeStamped):
    """A product's photo (#335), shown in the store in `sort_order`. Uploaded in two steps: the row is made with the
    key when the link is asked for, and is `ready` once the file has arrived. The key is never returned."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="images")
    key = models.CharField(max_length=300)
    alt = models.CharField(max_length=160, blank=True, default="")
    sort_order = models.PositiveIntegerField(default=0)
    ready = models.BooleanField(default=False)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return f"{self.product} photo {self.sort_order}"

class ProductPart(TimeStamped):
    """One part of a product made of several printed pieces, e.g. Dino: Leg x 4 (docs/05). A product
    without parts is printed as a whole. Parts are deactivated, never deleted."""

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="parts")
    name = models.CharField(max_length=80)
    qty_per_product = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    weight_g = models.DecimalField(max_digits=8, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), "product", name="part_name_unique_per_product"),
            models.CheckConstraint(condition=models.Q(qty_per_product__gt=0), name="part_qty_positive"),
            models.CheckConstraint(condition=models.Q(weight_g__gte=0), name="part_weight_not_negative"),
        ]

    def __str__(self):
        return f"{self.product.sku} {self.name} x{self.qty_per_product}"


class PartAlias(TimeStamped):
    """An object name from a sliced file that means this part, remembered once a person picked it.
    `product` is copied from the part so the database keeps an alias unique per product."""

    part = models.ForeignKey(ProductPart, on_delete=models.CASCADE, related_name="aliases")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="+")
    alias = models.CharField(max_length=255)

    class Meta:
        constraints = [models.UniqueConstraint(Lower("alias"), "product", name="alias_unique_per_product")]

    def __str__(self):
        return f"{self.alias} -> {self.part}"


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


class LithophaneSize(TimeStamped):
    """A flat lithophane size the store offers (docs/05 "lithophane_size"). Each size belongs to a
    unit-tracked lithophane product, so orders and print plates group by size. Sizes are made inactive,
    never deleted. Geometry follows docs/05 "Lithophane geometry"."""

    class Orientation(models.TextChoices):
        PORTRAIT = "portrait"
        LANDSCAPE = "landscape"
        SQUARE = "square"

    name = models.CharField(max_length=80)
    width_mm = models.DecimalField(max_digits=6, decimal_places=1)
    height_mm = models.DecimalField(max_digits=6, decimal_places=1)
    orientation = models.CharField(max_length=10, choices=Orientation.choices, editable=False)
    min_thickness_mm = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("0.80"))
    max_thickness_mm = models.DecimalField(max_digits=4, decimal_places=2, default=Decimal("3.00"))
    border_mm = models.DecimalField(max_digits=4, decimal_places=1, default=Decimal("3.0"))
    # e.g. "Wooden stand": what the store says comes with it; its cost is a bill-of-materials line (#318, #320)
    addon_name = models.CharField(max_length=80, blank=True)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="lithophane_sizes")
    active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    # slicer profiles for this size instead of the lithophane defaults (production.profiles.resolve; #239)
    process_profile = models.ForeignKey("production.SlicerProfile", null=True, blank=True, on_delete=models.PROTECT,
                                        related_name="+")
    filament_profile = models.ForeignKey("production.SlicerProfile", null=True, blank=True,
                                         on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="lithophane_size_name_unique"),
            models.CheckConstraint(condition=models.Q(width_mm__gt=0, height_mm__gt=0,
                                                      width_mm__lte=256, height_mm__lte=256),
                                   name="lithophane_size_fits_the_printer"),
            models.CheckConstraint(condition=models.Q(min_thickness_mm__gt=0,
                                                      max_thickness_mm__gt=models.F("min_thickness_mm")),
                                   name="lithophane_size_thickness_valid"),
            models.CheckConstraint(condition=models.Q(border_mm__gte=0),
                                   name="lithophane_size_not_negative"),
            models.CheckConstraint(
                condition=models.Q(width_mm__gt=models.F("border_mm") * 2, height_mm__gt=models.F("border_mm") * 2),
                name="lithophane_size_border_leaves_room"),
            models.CheckConstraint(condition=models.Q(orientation__in=["portrait", "landscape", "square"]),
                                   name="lithophane_size_orientation_valid"),
        ]

    def __str__(self):
        return self.name

    @staticmethod
    def orientation_for(width, height) -> str:
        if width == height:
            return LithophaneSize.Orientation.SQUARE
        return LithophaneSize.Orientation.PORTRAIT if height > width else LithophaneSize.Orientation.LANDSCAPE

    def clean(self):
        import unicodedata

        super().clean()
        self.name = " ".join(unicodedata.normalize("NFC", self.name or "").split())
        self.addon_name = " ".join(unicodedata.normalize("NFC", self.addon_name or "").split())
        if self.name and LithophaneSize.objects.filter(name__iexact=self.name).exclude(pk=self.pk).exists():
            raise ValidationError({"name": "A size with this name already exists (any case)."})
        if self.product_id and not (self.product.category == Product.Category.LITHOPHANE
                                    and self.product.tracking_level == Product.Tracking.UNIT):
            raise ValidationError({"product": "Choose a unit-tracked lithophane product."})

    def save(self, *args, **kwargs):
        if self.width_mm is not None and self.height_mm is not None:
            self.orientation = self.orientation_for(self.width_mm, self.height_mm)
        super().save(*args, **kwargs)


class DesignSlice(TimeStamped):
    """A ready-made design sliced at one lithophane size: its print file and price (docs/05 "design_slice")."""

    class Status(models.TextChoices):
        SLICING = "slicing"
        READY = "ready"
        FAILED = "failed"

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="design_slices")
    size = models.ForeignKey(LithophaneSize, on_delete=models.PROTECT, related_name="design_slices")
    params = models.JSONField(default=dict, blank=True)  # the thickness and border it was built with
    grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    minutes = models.PositiveIntegerField(null=True, blank=True)
    sliced_3mf_key = models.CharField(max_length=300, blank=True)
    suggested_price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    price_override = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SLICING)
    failure_reason = models.CharField(max_length=500, blank=True)
    slice_started_at = models.DateTimeField(null=True, blank=True)
    # the slicer profile versions it was sliced with: {"machine": id, "process": id, "filament": id}
    slice_profiles = models.JSONField(default=dict, blank=True)
    # the price steps as they were when the price was set (#334): the order page shows the Owner what it was sold at
    price_steps = models.JSONField(default=dict, blank=True)
    # each request to slice counts up; a worker saves only the result of the latest one (an older run is dropped)
    slice_request = models.PositiveIntegerField(default=0)
    # the design printed ahead at this size and kept in stock (#362): sold from stock while it has some, at the
    # design's price; unlinked (keeping its stock) when the artwork or the size's shape changes
    stock_product = models.OneToOneField(Product, null=True, blank=True, on_delete=models.PROTECT,
                                         related_name="design_slice_stock")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["product", "size"], name="design_slice_one_per_size"),
            models.CheckConstraint(condition=models.Q(status__in=["slicing", "ready", "failed"]),
                                   name="design_slice_status_valid"),
            models.CheckConstraint(
                condition=(models.Q(grams__gte=0) | models.Q(grams__isnull=True))
                & (models.Q(suggested_price__gte=0) | models.Q(suggested_price__isnull=True))
                & (models.Q(price_override__gt=0) | models.Q(price_override__isnull=True)),
                name="design_slice_figures_valid"),
            models.CheckConstraint(
                condition=~models.Q(status="ready")
                | models.Q(grams__isnull=False, minutes__isnull=False, suggested_price__isnull=False),
                name="design_slice_ready_has_figures"),
        ]

    @property
    def price(self):
        return self.price_override if self.price_override is not None else self.suggested_price

    def __str__(self):
        return f"{self.product.sku} at {self.size.name}"


class Component(TimeStamped):
    """A bought part that goes into a finished piece, at its cost per unit (docs/05 "component"): an LED strip
    per metre, a USB port or a switch per piece. Bills of materials pick them; made inactive, never deleted."""

    class Unit(models.TextChoices):
        PIECE = "pc"
        METRE = "m"
        GRAM = "g"

    name = models.CharField(max_length=120)
    unit = models.CharField(max_length=4, choices=Unit.choices, default=Unit.PIECE)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    notes = models.CharField(max_length=500, blank=True)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="component_name_unique"),
            models.CheckConstraint(condition=models.Q(unit__in=["pc", "m", "g"]), name="component_unit_valid"),
            models.CheckConstraint(condition=models.Q(unit_cost__gte=0), name="component_cost_not_negative"),
        ]

    def __str__(self):
        return f"{self.name} ({self.unit_cost}/{self.unit})"

    def clean(self):
        """Django admin: tidy the name as the services do, so "LED  strip" cannot sit beside "LED strip"."""
        import unicodedata

        super().clean()
        self.name = " ".join(unicodedata.normalize("NFC", self.name or "").split())
        self.notes = " ".join((self.notes or "").split())
        if self.name and Component.objects.filter(name__iexact=self.name).exclude(pk=self.pk).exists():
            raise ValidationError({"name": "A component with this name already exists (any case)."})


class BomLine(TimeStamped):
    """One line of a bill of materials (docs/05 "bom_line"; #318, #319): what a lithophane size or a honeycomb frame
    needs besides its own print, priced into every piece. A bought component x qty, or a printed part (such as
    the photo frame) with the grams and minutes typed in or read from its sliced .3mf. Belongs to exactly one
    size or frame; it is configuration, so a removed line is deleted (the audit log keeps it)."""

    class Kind(models.TextChoices):
        COMPONENT = "component"  # a bought part x qty
        PRINTED = "printed"  # a part printed here, costed like a print

    class Source(models.TextChoices):
        TYPED = "typed", "Typed in"
        FILE = "file", "Sliced .3mf"

    lithophane_size = models.ForeignKey(LithophaneSize, null=True, blank=True, on_delete=models.CASCADE,
                                        related_name="bom_lines")
    frame_size = models.ForeignKey("honeycomb.FrameSize", null=True, blank=True, on_delete=models.CASCADE,
                                   related_name="bom_lines")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.COMPONENT)
    component = models.ForeignKey(Component, null=True, blank=True, on_delete=models.PROTECT,
                                  related_name="bom_lines")
    qty = models.DecimalField(max_digits=10, decimal_places=3, default=1)
    # printed parts only
    name = models.CharField(max_length=80, blank=True, default="")
    source = models.CharField(max_length=8, choices=Source.choices, blank=True, default="")
    grams = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    minutes = models.PositiveIntegerField(null=True, blank=True)
    filament_cost_per_kg = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True,
                                               help_text="Empty uses the lithophane_cost_per_kg setting.")
    sliced_3mf_key = models.CharField(max_length=255, blank=True, default="")  # never returned by the API
    pending_3mf_key = models.CharField(max_length=255, blank=True, default="")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(models.Q(lithophane_size__isnull=False, frame_size__isnull=True)
                           | models.Q(lithophane_size__isnull=True, frame_size__isnull=False)),
                name="bom_line_one_owner"),
            models.CheckConstraint(condition=models.Q(kind__in=["component", "printed"]), name="bom_line_kind_valid"),
            models.CheckConstraint(condition=~models.Q(kind="component") | models.Q(component__isnull=False),
                                   name="bom_line_component_needs_component"),
            models.CheckConstraint(
                condition=~models.Q(kind="component") | models.Q(
                    name="", source="", grams__isnull=True, minutes__isnull=True, filament_cost_per_kg__isnull=True,
                    sliced_3mf_key="", pending_3mf_key=""),
                name="bom_line_component_has_no_print"),
            models.CheckConstraint(
                condition=~models.Q(kind="printed") | (models.Q(component__isnull=True, source__in=["typed", "file"],
                                                                qty=1) & ~models.Q(name="")),
                name="bom_line_printed_valid"),
            models.CheckConstraint(
                condition=~models.Q(source="typed") | models.Q(grams__isnull=False, minutes__isnull=False),
                name="bom_line_typed_has_numbers"),
            models.CheckConstraint(
                condition=(models.Q(grams__isnull=True) | models.Q(grams__gte=0))
                & (models.Q(filament_cost_per_kg__isnull=True) | models.Q(filament_cost_per_kg__gte=0)),
                name="bom_line_print_numbers_not_negative"),
            models.CheckConstraint(condition=models.Q(qty__gt=0), name="bom_line_qty_positive"),
            models.UniqueConstraint("lithophane_size", "component", condition=models.Q(lithophane_size__isnull=False),
                                    name="bom_line_component_once_per_size"),
            models.UniqueConstraint("frame_size", "component", condition=models.Q(frame_size__isnull=False),
                                    name="bom_line_component_once_per_frame"),
            models.UniqueConstraint(Lower("name"), "lithophane_size",
                                    condition=models.Q(kind="printed", lithophane_size__isnull=False),
                                    name="bom_line_printed_name_once_per_size"),
            models.UniqueConstraint(Lower("name"), "frame_size",
                                    condition=models.Q(kind="printed", frame_size__isnull=False),
                                    name="bom_line_printed_name_once_per_frame"),
        ]

    def __str__(self):
        return self.name if self.kind == self.Kind.PRINTED else f"{self.component} x {self.qty}"
