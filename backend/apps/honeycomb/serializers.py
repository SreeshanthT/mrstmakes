from rest_framework import serializers

from apps.catalog.models import Product
from apps.core.serializers import photo_on_sale
from apps.production.models import SlicerProfile

from . import services
from .models import FrameSize, HoneycombDesign


class FrameSizeSerializer(serializers.ModelSerializer):
    """A frame size (docs/06 "/honeycomb/frame-sizes/"). `orientations` carries the drawing and printed size of
    each offered orientation; `problem` is why it cannot be printed (null when it can)."""

    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(deleted_at__isnull=True))
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    process_profile = serializers.PrimaryKeyRelatedField(queryset=SlicerProfile.objects.all(), allow_null=True,
                                                         required=False)
    filament_profile = serializers.PrimaryKeyRelatedField(queryset=SlicerProfile.objects.all(), allow_null=True,
                                                          required=False)
    # line art (#309): the white part's filament; null = the honeycomb white default
    white_filament_profile = serializers.PrimaryKeyRelatedField(queryset=SlicerProfile.objects.all(),
                                                                allow_null=True, required=False)
    orientations = serializers.SerializerMethodField()
    problem = serializers.SerializerMethodField()
    offer_problem = serializers.SerializerMethodField()
    # the desk stands that fit it (#336): one product per offered orientation
    stands = serializers.SerializerMethodField()
    last_test = serializers.SerializerMethodField()
    # the bill of materials' bought parts (#318), only with core.view_costs
    components_cost = serializers.SerializerMethodField()

    # its product is sold from a customer's photo now (#385); false = researching
    on_sale = serializers.SerializerMethodField()

    def get_on_sale(self, size):
        return photo_on_sale(self.context, size.style)

    def get_components_cost(self, size):
        from apps.catalog.bom_views import components_cost_field

        return components_cost_field(size, self.context)

    def get_last_test(self, size):
        # one frame's answer only: on the list it would cost queries (and a state write) per row
        view = self.context.get("view")
        return services.last_test(size) if getattr(view, "action", None) != "list" else None

    class Meta:
        model = FrameSize
        fields = ["id", "name", "style", "shape", "art_width_mm", "art_height_mm", "frame_width_mm", "allow_portrait",
                  "allow_landscape", "addon_name", "product", "product_sku", "process_profile",
                  "filament_profile", "white_filament_profile", "stand_portrait", "stand_landscape", "stands", "active",
                  "sort_order",
                  "orientations", "problem", "offer_problem", "last_test", "components_cost", "on_sale",
                  "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]
        validators = []  # the name check (any case, per shape) and the rules are in services

    def _problem(self, size):
        if not hasattr(size, "_problem"):  # once per row: both fields need it
            size._problem = services.problem(size)
        return size._problem

    def get_orientations(self, size):
        return services.orientations(size) if not self._problem(size) else []

    def get_problem(self, size):
        return self._problem(size)

    def get_stands(self, size):
        out = []
        for orient in size.orientations():
            stand = size.stand_portrait if orient == "portrait" else size.stand_landscape
            if stand is not None:
                out.append({"orient": orient, "product": stand.pk, "sku": stand.sku, "name": stand.name,
                            "has_stl": bool(stand.stl_key)})
        return out

    def get_offer_problem(self, size):
        """Why the store does not offer it (#327): the printer or a missing white filament; or null."""
        return services.offer_problem(size)


class HoneycombDesignSerializer(serializers.ModelSerializer):
    """A ready-made honeycomb design for staff (docs/06 "/honeycomb/designs/"). Keys never appear: `art_url` and
    `prepared_url` are short-lived links."""

    art_url = serializers.SerializerMethodField()
    prepared_url = serializers.SerializerMethodField()
    settings = serializers.DictField(required=False)

    class Meta:
        model = HoneycombDesign
        fields = ["id", "name", "description", "orient", "settings", "status", "failure_reason", "published",
                  "featured", "sort", "active", "art_url", "prepared_url", "created_at", "updated_at"]
        read_only_fields = ["status", "failure_reason", "created_at", "updated_at"]

    def _link(self, key):
        from apps.core import storage

        return storage.download_url(key, services.DESIGN_LINK_SECONDS) if key else None

    def get_art_url(self, design):
        return self._link(design.art_key)

    def get_prepared_url(self, design):
        return self._link(design.prepared_key)


class DesignStockSerializer(serializers.Serializer):
    frame = serializers.IntegerField(min_value=1)


class DesignPriceSerializer(serializers.Serializer):
    frame = serializers.IntegerField(min_value=1)
    price_override = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=1, allow_null=True)
