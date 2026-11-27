from rest_framework import serializers

from apps.core.permissions import can_see_costs

from .models import StockLot, StockMovement


class LotSerializer(serializers.ModelSerializer):
    available = serializers.IntegerField(read_only=True)

    class Meta:
        model = StockLot
        fields = ["id", "product", "batch", "on_hand", "reserved", "available", "location", "unit_cost", "created_at"]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):  # the cost per good unit needs core.view_costs
            data.pop("unit_cost", None)
        return data


class MovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = StockMovement
        fields = ["id", "lot", "movement_type", "qty", "order_item", "reason", "actor", "occurred_at"]
        read_only_fields = fields


class AdjustSerializer(serializers.Serializer):
    qty = serializers.IntegerField()
    reason = serializers.CharField(max_length=200)
