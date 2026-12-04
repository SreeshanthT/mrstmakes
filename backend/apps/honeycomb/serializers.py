from rest_framework import serializers

from apps.catalog.models import Product
from apps.production.models import SlicerProfile

from . import services
from .models import FrameSize


class FrameSizeSerializer(serializers.ModelSerializer):
    """A frame size (docs/06 "/honeycomb/frame-sizes/"). `orientations` carries the drawing and printed size of
    each offered orientation; `problem` is why it cannot be printed (null when it can)."""

    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(deleted_at__isnull=True))
    product_sku = serializers.CharField(source="product.sku", read_only=True)
    process_profile = serializers.PrimaryKeyRelatedField(queryset=SlicerProfile.objects.all(), allow_null=True,
                                                         required=False)
    filament_profile = serializers.PrimaryKeyRelatedField(queryset=SlicerProfile.objects.all(), allow_null=True,
                                                          required=False)
    orientations = serializers.SerializerMethodField()
    problem = serializers.SerializerMethodField()
    last_test = serializers.SerializerMethodField()

    def get_last_test(self, size):
        # one frame's answer only: on the list it would cost queries (and a state write) per row
        view = self.context.get("view")
        return services.last_test(size) if getattr(view, "action", None) != "list" else None

    class Meta:
        model = FrameSize
        fields = ["id", "name", "shape", "art_width_mm", "art_height_mm", "frame_width_mm", "allow_portrait",
                  "allow_landscape", "addon_name", "addon_price", "product", "product_sku", "process_profile",
                  "filament_profile", "active", "sort_order", "orientations", "problem", "last_test", "created_at",
                  "updated_at"]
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
