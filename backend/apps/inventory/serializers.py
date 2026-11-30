from rest_framework import serializers

from apps.core.permissions import can_see_costs

from .models import PartStockLot, PartStockMovement, StockLot, StockMovement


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



class PartLotSerializer(serializers.ModelSerializer):
    part_name = serializers.CharField(source="part.name", read_only=True)
    product = serializers.IntegerField(source="part.product_id", read_only=True)
    batch_no = serializers.CharField(source="batch.batch_no", default=None, read_only=True)

    class Meta:
        model = PartStockLot
        fields = ["id", "part", "part_name", "product", "batch", "batch_no", "on_hand", "unit_cost", "created_at"]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):
            data.pop("unit_cost", None)
        return data


class PartCountSerializer(serializers.Serializer):
    qty = serializers.IntegerField(min_value=-100000, max_value=100000)
    reason = serializers.CharField(max_length=200)
