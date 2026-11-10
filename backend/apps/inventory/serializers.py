from rest_framework import serializers

from .models import StockLot, StockMovement


class LotSerializer(serializers.ModelSerializer):
    available = serializers.IntegerField(read_only=True)

    class Meta:
        model = StockLot
        fields = ["id", "product", "batch", "on_hand", "reserved", "available", "location", "unit_cost", "created_at"]
        read_only_fields = fields


class MovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = StockMovement
        fields = ["id", "lot", "movement_type", "qty", "order_item", "reason", "actor", "occurred_at"]
        read_only_fields = fields


class AdjustSerializer(serializers.Serializer):
    qty = serializers.IntegerField()
    reason = serializers.CharField(max_length=200)
