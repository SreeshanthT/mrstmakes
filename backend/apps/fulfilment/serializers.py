from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from apps.core import storage
from apps.sales.models import OrderItem

from .models import LithophaneUnit, Shipment, ShipmentEvent
from .services import IMAGE_TYPES


class ShipSerializer(serializers.Serializer):
    weight_g = serializers.IntegerField(min_value=1, max_value=30000)
    dimensions_cm = serializers.ListField(
        child=serializers.DecimalField(
            max_digits=6, decimal_places=1, min_value=Decimal("0.1"), max_value=Decimal("200")
        ),
        min_length=3, max_length=3,
    )


class ShipmentEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShipmentEvent
        fields = ["id", "status", "location", "occurred_at"]


class ShipmentSummarySerializer(serializers.ModelSerializer):
    """Shown inside the order detail."""

    class Meta:
        model = Shipment
        fields = ["id", "carrier", "awb", "status", "shipped_at", "delivered_at"]
        read_only_fields = fields


class ShipmentSerializer(serializers.ModelSerializer):
    """List view. The storage key of the label is never exposed; the detail gives a short-lived link."""

    order_no = serializers.CharField(source="order.order_no", read_only=True)

    class Meta:
        model = Shipment
        fields = [
            "id", "order", "order_no", "carrier", "awb", "status", "shipped_at", "delivered_at",
            "created_at", "updated_at",
        ]
        read_only_fields = fields


class ShipmentDetailSerializer(ShipmentSerializer):
    events = serializers.SerializerMethodField()
    label_url = serializers.SerializerMethodField()
    order_status = serializers.CharField(source="order.status", read_only=True)
    items = serializers.SerializerMethodField()

    class Meta(ShipmentSerializer.Meta):
        fields = ShipmentSerializer.Meta.fields + ["label_url", "events", "order_status", "items"]
        read_only_fields = fields

    def get_items(self, shipment):
        """The order's lines with what shipped from stock and what may still be restocked (#351). Order-level counts:
        an order ships once (only from ready), so they are this shipment's."""
        from apps.catalog.models import Product

        from .services import line_counts

        counts = line_counts(shipment.order)
        rows = []
        for item in shipment.order.items.select_related("product").order_by("id"):
            shipped, restockable = counts.get(item.pk, (0, 0))
            rows.append({
                "order_item": item.pk, "sku": item.product.sku, "name": item.product.name, "qty": item.qty,
                "from_stock": item.product.tracking_level == Product.Tracking.BATCH,
                "shipped": shipped, "restockable": restockable,
            })
        return rows

    def get_events(self, shipment):
        events = shipment.events.order_by("-occurred_at", "-id")
        return ShipmentEventSerializer(events, many=True).data

    def get_label_url(self, shipment):
        return storage.download_url(shipment.label_key) if shipment.label_key else None


class ReturnSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class RestockLineSerializer(serializers.Serializer):
    order_item = serializers.PrimaryKeyRelatedField(queryset=OrderItem.objects.all())
    qty = serializers.IntegerField(min_value=1, max_value=10000)
    reason = serializers.CharField(max_length=200)  # what the inspection found, e.g. "inspected OK"


class RestockSerializer(serializers.Serializer):
    items = RestockLineSerializer(many=True, allow_empty=False)


class LithophaneUnitSerializer(serializers.ModelSerializer):
    """Storage keys are never returned; the detail gives short-lived links."""

    order = serializers.IntegerField(source="order_item.order_id", read_only=True)
    order_no = serializers.CharField(source="order_item.order.order_no", read_only=True)
    product = serializers.IntegerField(source="order_item.product_id", read_only=True)
    batch_no = serializers.CharField(source="batch.batch_no", read_only=True, default=None)
    batch_status = serializers.CharField(source="batch.status", read_only=True, default=None)
    has_photo = serializers.SerializerMethodField()
    has_preview = serializers.SerializerMethodField()
    source = serializers.SerializerMethodField()

    class Meta:
        model = LithophaneUnit
        fields = [
            "id", "unit_code", "order", "order_no", "order_item", "product", "status", "size", "consent_at", "approved_at",
            "batch", "batch_no", "batch_status", "has_photo", "has_preview", "photo_deleted_at", "source", "quote", "params", "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_has_photo(self, unit):
        return bool(unit.photo_key) and unit.photo_deleted_at is None

    def get_has_preview(self, unit):
        return bool(unit.preview_key)

    def get_source(self, unit):
        """Where the order came from: the website (a quote) or WhatsApp (staff upload the photo)."""
        return "store" if unit.quote_id else "whatsapp"


class LithophaneUnitDetailSerializer(LithophaneUnitSerializer):
    """Adds short-lived links (never the keys) and, for a web unit, how its model was built."""

    photo_url = serializers.SerializerMethodField()
    preview_url = serializers.SerializerMethodField()
    sliced_3mf_url = serializers.SerializerMethodField()
    thickness = serializers.SerializerMethodField()

    class Meta(LithophaneUnitSerializer.Meta):
        fields = LithophaneUnitSerializer.Meta.fields + ["photo_url", "preview_url", "sliced_3mf_url", "thickness"]
        read_only_fields = fields

    def get_sliced_3mf_url(self, unit):
        """The unit's own copy of the print file the quote was priced from, while it exists (it goes with the
        photo). Its key is under the unit code: the link never carries the quote token."""
        return storage.download_url(unit.print_file_key) if unit.print_file_key else None

    def get_thickness(self, unit):
        """The thickness the model was built with, recorded when it was sliced (a size may change later)."""
        value = (unit.params or {}).get("thickness")
        return value if isinstance(value, dict) else None

    def get_photo_url(self, unit):
        return storage.download_url(unit.photo_key) if self.get_has_photo(unit) else None

    def get_preview_url(self, unit):
        return storage.download_url(unit.preview_key) if unit.preview_key else None


def _image_type(value):
    if value not in IMAGE_TYPES:
        raise serializers.ValidationError(f"Must be one of {', '.join(sorted(IMAGE_TYPES))}.")
    return value


class PhotoSerializer(serializers.Serializer):
    consent_at = serializers.DateTimeField()  # when the customer agreed to the photo being used
    content_type = serializers.CharField(validators=[_image_type])
    size = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")

    def validate_consent_at(self, value):
        if value > timezone.now():
            raise serializers.ValidationError("Consent cannot be in the future.")
        return value


class PreviewSerializer(serializers.Serializer):
    content_type = serializers.CharField(validators=[_image_type])


class RejectSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)  # what is wrong, e.g. "crack across the face"
