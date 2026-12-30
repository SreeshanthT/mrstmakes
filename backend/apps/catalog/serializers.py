from decimal import Decimal

from django.core.exceptions import ObjectDoesNotExist
from rest_framework import serializers

from apps.core.exceptions import DomainError
from apps.core.permissions import can_see_costs
from apps.core.serializers import photo_on_sale

from .models import Component, DesignSlice, FilamentSpool, LithophaneSize, PartAlias, Printer, Product, ProductPart
from .secrets import encrypt_code


class ProductSerializer(serializers.ModelSerializer):
    design_image_url = serializers.SerializerMethodField()
    # photos, print file and sliced file as 5-minute links; the keys are never returned (#335)
    images = serializers.SerializerMethodField()
    stl_url = serializers.SerializerMethodField()
    sliced_3mf_url = serializers.SerializerMethodField()
    # what one unit would sell for from its print configuration, before a batch has a real cost; costs only
    estimated_price = serializers.SerializerMethodField()
    # the shop (#338): the Website's suggested price beside the Owner's store price (costs only), and why it
    # cannot be listed yet
    suggested_store_price = serializers.SerializerMethodField()
    shop_problem = serializers.SerializerMethodField()

    class Meta:
        model = Product
        exclude = ["deleted_at", "design_image_key", "design_image_pending_key", "stl_key", "sliced_3mf_key",
                   "stl_pending_key", "sliced_pending_key"]  # keys are never returned
        read_only_fields = ["created_at", "updated_at", "weight_g", "print_minutes", "plate_grams", "plate_minutes",
                            "store_price", "shop_published"]  # set by POST /products/{id}/shop/ (the Owner)

    def get_suggested_store_price(self, product):
        from . import shop

        if not can_see_costs(self.context) or not self._one_product() or product.is_design                 or product.tracking_level != Product.Tracking.BATCH:
            return None  # one stocked product's answer only: pricing costs several queries
        found = shop.suggested_store_price(product, self.context.setdefault("_shop_cache", {}))
        return None if found is None else {"price": str(found["price"]), "from": found["from"]}

    def _one_product(self) -> bool:
        view = self.context.get("view")
        return view is not None and getattr(view, "action", None) != "list"

    def get_shop_problem(self, product):
        from . import shop

        if not self._one_product():
            return None  # one product's answer only: it costs a query
        return shop.listable_problem(product)

    def get_images(self, product):
        from apps.core import storage

        return [{"id": img.id, "url": storage.download_url(img.key), "alt": img.alt, "sort_order": img.sort_order}
                for img in product.images.all() if img.ready]

    def get_stl_url(self, product):
        from apps.core import storage

        return storage.download_url(product.stl_key) if product.stl_key else None

    def get_sliced_3mf_url(self, product):
        from apps.core import storage

        return storage.download_url(product.sliced_3mf_key) if product.sliced_3mf_key else None

    def get_estimated_price(self, product):
        from . import media

        if not can_see_costs(self.context):
            return None
        price = media.estimated_price(product, self.context.setdefault("_estimate_cache", {}))
        return None if price is None else str(price)

    def validate_specs(self, value):
        from . import media

        return media.clean_specs(value)

    def validate_units_per_plate(self, value):
        if value < 1:
            raise serializers.ValidationError("At least 1.")
        return value

    def get_design_image_url(self, product):
        from apps.core import storage

        return storage.download_url(product.design_image_key) if product.design_image_key else None

    def validate(self, attrs):
        def value(field):
            return attrs.get(field, getattr(self.instance, field, None) if self.instance else None)

        is_design = value("is_design") or False
        if is_design and (value("category") != Product.Category.LITHOPHANE
                          or (value("tracking_level") or Product.Tracking.BATCH) != Product.Tracking.UNIT):
            raise DomainError("design_not_lithophane", "Only a unit-tracked lithophane can be a ready-made design.",
                              {"is_design": ["Set the category to lithophane and tracking to unit first."]},
                              status_code=400)
        publishing = value("store_published") or False
        if publishing and not is_design:
            raise DomainError("publish_needs_design", "Only a ready-made design can be shown in the store.",
                              {"store_published": ["Mark it as a design first."]}, status_code=400)
        if publishing and not (self.instance and self.instance.design_image_key):
            raise DomainError("publish_needs_image", "Upload the design's artwork before showing it in the store.",
                              {"store_published": ["Upload the artwork first."]}, status_code=400)
        # the home page shows only designs on sale; taking one off sale takes it off the home page too
        if attrs.get("store_featured") and not publishing:
            raise DomainError("feature_needs_publish", "Put the design on sale before showing it on the home page.",
                              {"store_featured": ["Put it on sale first."]}, status_code=400)
        if not publishing and (self.instance is not None and self.instance.store_featured):
            attrs["store_featured"] = False
        becoming_published = attrs.get("store_published") and not (self.instance and self.instance.store_published)
        # checked when it goes on sale: a published design being sliced again stays editable meanwhile
        if becoming_published and not self.instance.design_slices.filter(status="ready", size__active=True).exists():
            raise DomainError("design_not_sliced", "Slice the design at a size before showing it in the store.",
                              {"store_published": ["Slice it first (Slice at every size)."]})
        # a product with parts stays batch-tracked: unit-tracked products (lithophane) have no parts
        if (self.instance is not None and attrs.get("tracking_level") == Product.Tracking.UNIT
                and self.instance.parts.exists()):
            raise DomainError("parts_not_allowed", "A product with parts cannot be unit-tracked.",
                              {"tracking_level": ["Remove the parts first, or keep it batch-tracked."]},
                              status_code=400)
        from . import media

        # checked when chosen: a profile made inactive later does not block other edits that resend it unchanged
        def chosen(field):
            new = attrs.get(field)
            return None if self.instance is not None and new is not None and \
                getattr(self.instance, f"{field}_id") == new.pk else new
        media.check_profiles(process_profile=chosen("process_profile"), filament_profile=chosen("filament_profile"))
        # a product that lithophane sizes point at stays a unit-tracked lithophane (docs/05 lithophane_size)
        if self.instance is not None and self.instance.lithophane_sizes.exists():
            moved = {f: attrs[f] for f in ("category", "tracking_level")
                     if f in attrs and attrs[f] != getattr(self.instance, f)}
            if moved:
                raise DomainError("product_has_sizes", "Lithophane sizes use this product.",
                                  {f: ["Lithophane sizes use this product; point them at another first."]
                                   for f in moved}, status_code=400)
        return attrs


class PrinterSerializer(serializers.ModelSerializer):
    # the LAN access code is write-only: "" clears it; the answer only says whether one is stored
    access_code = serializers.RegexField(r"^[A-Za-z0-9]{8}$", write_only=True, required=False, allow_blank=True,
                                         error_messages={"invalid": "The access code is 8 letters or digits."})
    access_code_set = serializers.SerializerMethodField()
    live = serializers.SerializerMethodField()
    assignment = serializers.SerializerMethodField()  # the batch it prints for (P1.8)

    class Meta:
        model = Printer
        exclude = ["access_code_enc"]
        read_only_fields = ["status", "created_at", "updated_at"]  # status changes only through batches

    def get_assignment(self, printer):
        try:
            row = printer.assignment
        except ObjectDoesNotExist:  # works for no batch
            return None
        return {"batch": row.batch_id, "batch_no": row.batch.batch_no}

    def get_access_code_set(self, printer):
        return bool(printer.access_code_enc)

    def get_live(self, printer):
        from apps.production.services import live_block

        return live_block(getattr(printer, "live_status", None))

    def validate(self, attrs):
        def value(name):
            if name in attrs:
                return attrs[name]
            if self.instance is not None:
                return getattr(self.instance, name)
            return Printer._meta.get_field(name).get_default()

        errors = Printer.cost_errors(value("purchase_cost"), value("resale_value"), value("parts_budget"))
        if value("connection") == Printer.Connection.BAMBU_LAN:
            for name, label in (("host", "IP address"), ("serial_no", "serial number")):
                if not (value(name) or "").strip():
                    errors[name] = [f"A LAN printer needs its {label}."]
        if errors:
            raise serializers.ValidationError(errors)
        if "access_code" in attrs:
            attrs["access_code_enc"] = encrypt_code(attrs.pop("access_code"))
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):  # printer costs need core.view_costs, like every other cost figure
            for name in Printer.COST_FIELDS:
                data.pop(name, None)
        return data


class FilamentSpoolSerializer(serializers.ModelSerializer):
    class Meta:
        model = FilamentSpool
        fields = "__all__"
        read_only_fields = ["grams_left", "created_at", "updated_at"]  # reduced only by batch usage

    def create(self, validated_data):
        validated_data["grams_left"] = validated_data["grams_initial"]
        return super().create(validated_data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):  # entered when a spool is added, read back only with core.view_costs
            data.pop("cost_per_kg", None)
        return data


class PartAliasSerializer(serializers.ModelSerializer):
    class Meta:
        model = PartAlias
        fields = ["id", "part", "alias", "created_at"]
        read_only_fields = ["part", "created_at"]


class ProductPartSerializer(serializers.ModelSerializer):
    aliases = PartAliasSerializer(many=True, read_only=True)

    class Meta:
        model = ProductPart
        fields = ["id", "product", "name", "qty_per_product", "weight_g", "active", "aliases", "created_at",
                  "updated_at"]
        read_only_fields = ["product", "created_at", "updated_at"]
        extra_kwargs = {"qty_per_product": {"min_value": 1}, "weight_g": {"min_value": 0}}


class LithophaneSizeSerializer(serializers.ModelSerializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(deleted_at__isnull=True))
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    last_test = serializers.SerializerMethodField()
    # the bill of materials' bought parts (#318), only with core.view_costs
    components_cost = serializers.SerializerMethodField()
    # sold from a customer's photo now (#385); false = researching
    on_sale = serializers.SerializerMethodField()

    def get_on_sale(self, size):
        return photo_on_sale(self.context, "lithophane")

    def get_components_cost(self, size):
        from .bom_views import components_cost_field

        return components_cost_field(size, self.context)

    def get_last_test(self, size):
        from apps.store.services import last_test

        return last_test(size, with_costs=can_see_costs(self.context))

    class Meta:
        model = LithophaneSize
        fields = ["id", "name", "width_mm", "height_mm", "orientation", "min_thickness_mm", "max_thickness_mm",
                  "border_mm", "addon_name", "product", "product_sku", "active", "sort_order",
                  "process_profile", "filament_profile", "last_test", "components_cost", "on_sale",
                  "created_at", "updated_at"]
        read_only_fields = ["orientation", "created_at", "updated_at"]
        validators = []  # the name check (any case) and the rules are in services.create_size / update_size


class DesignRowSerializer(ProductSerializer):
    """GET /products/designs/: a design with how many sizes are ready to sell and its lowest price."""
    ready_sizes = serializers.IntegerField(read_only=True)
    from_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, allow_null=True)


class DesignCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=160)
    store_description = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class DesignSliceSerializer(serializers.Serializer):
    """A design at one size. Grams and minutes (costs) only with core.view_costs; keys never, links only."""

    id = serializers.IntegerField()
    size = serializers.SerializerMethodField()
    status = serializers.CharField()
    suggested_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    price_override = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    grams = serializers.DecimalField(max_digits=10, decimal_places=2, allow_null=True)
    minutes = serializers.IntegerField(allow_null=True)
    sliced_3mf_url = serializers.SerializerMethodField()
    failure_reason = serializers.CharField()
    updated_at = serializers.DateTimeField()
    # the design printed ahead at this size (#362): {product, sku, available}, or null until made
    stock = serializers.SerializerMethodField()

    def get_stock(self, row):
        """`available` comes from the view's one read of every row (context `available`)."""
        if not row.stock_product_id:
            return None
        return {"product": row.stock_product_id, "sku": row.stock_product.sku,
                "available": self.context.get("available", {}).get(row.stock_product_id, 0)}

    def get_size(self, row):
        return {"id": row.size_id, "name": row.size.name, "active": row.size.active}

    def get_sliced_3mf_url(self, row):
        from apps.core import storage

        if row.status != "ready" or not row.sliced_3mf_key:
            return None
        return storage.download_url(row.sliced_3mf_key)

    def to_representation(self, row):
        data = super().to_representation(row)
        if not can_see_costs(self.context):
            data.pop("grams", None)
            data.pop("minutes", None)
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if not (user and user.has_perm("catalog.change_product")):  # raw errors only for those who can act on them
            data["failure_reason"] = "Could not be sliced." if row.status == "failed" else ""
        return data


class DesignStockSerializer(serializers.Serializer):
    slice = serializers.IntegerField(min_value=1)


class DesignPriceSerializer(serializers.Serializer):
    slice = serializers.IntegerField(min_value=1)
    price_override = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("1"),
                                              allow_null=True)


class ComponentSerializer(serializers.ModelSerializer):
    """A bought part and its cost per unit (#317). Rules and the name check are in services."""

    class Meta:
        model = Component
        fields = ["id", "name", "unit", "unit_cost", "notes", "active", "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]
        validators = []

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):  # costs are read only with core.view_costs, as a spool's are
            data.pop("unit_cost", None)
        return data


class ShopSerializer(serializers.Serializer):
    """POST /products/{id}/shop/ (#338)."""

    store_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True, required=False)
    shop_published = serializers.BooleanField(required=False)
