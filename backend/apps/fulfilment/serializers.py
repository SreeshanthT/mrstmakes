from decimal import Decimal

from rest_framework import serializers

from apps.core import storage
from apps.sales.models import OrderItem

from .models import Shipment, ShipmentEvent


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

    class Meta(ShipmentSerializer.Meta):
        fields = ShipmentSerializer.Meta.fields + ["label_url", "events"]
        read_only_fields = fields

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
