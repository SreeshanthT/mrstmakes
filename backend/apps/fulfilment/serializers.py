from rest_framework import serializers

from .models import Shipment, ShipmentEvent


class ShipSerializer(serializers.Serializer):
    weight_g = serializers.IntegerField(min_value=1, max_value=30000)
    dimensions_cm = serializers.ListField(
        child=serializers.DecimalField(max_digits=6, decimal_places=1, min_value=0.1, max_value=200),
        min_length=3, max_length=3,
    )


class ShipmentEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShipmentEvent
        fields = ["id", "status", "location", "occurred_at"]


class ShipmentSerializer(serializers.ModelSerializer):
    order_no = serializers.CharField(source="order.order_no", read_only=True)
    events = ShipmentEventSerializer(many=True, read_only=True)

    class Meta:
        model = Shipment
        fields = [
            "id", "order", "order_no", "carrier", "awb", "label_key", "status", "shipped_at", "delivered_at",
            "events", "created_at", "updated_at",
        ]
        read_only_fields = fields
