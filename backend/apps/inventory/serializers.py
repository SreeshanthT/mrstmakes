from rest_framework import serializers

from apps.core.permissions import can_see_costs

from .models import PartStockLot, PartStockMovement, StockLot, StockMovement


class LotSerializer(serializers.ModelSerializer):
    available = serializers.IntegerField(read_only=True)
    sku = serializers.CharField(source="product.sku", read_only=True)
    product_name = serializers.CharField(source="product.name", read_only=True)
    batch_no = serializers.CharField(source="batch.batch_no", default=None, read_only=True)

    class Meta:
        model = StockLot
        fields = ["id", "product", "sku", "product_name", "batch", "batch_no", "on_hand", "reserved", "available",
                  "location", "unit_cost", "created_at"]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):  # the cost per good unit needs core.view_costs
            data.pop("unit_cost", None)
        return data


class MovementSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.username", default=None, read_only=True)
    order_id = serializers.IntegerField(source="order_item.order_id", default=None, read_only=True)
    order_no = serializers.CharField(source="order_item.order.order_no", default=None, read_only=True)

    class Meta:
        model = StockMovement
        fields = ["id", "lot", "movement_type", "qty", "order_item", "order_id", "order_no", "reason", "actor",
                  "actor_name", "occurred_at"]
        read_only_fields = fields


class AdjustSerializer(serializers.Serializer):
    qty = serializers.IntegerField(min_value=-100000, max_value=100000)
    reason = serializers.CharField(max_length=200)



class PartLotSerializer(serializers.ModelSerializer):
    part_name = serializers.CharField(source="part.name", read_only=True)
    product = serializers.IntegerField(source="part.product_id", read_only=True)
    sku = serializers.CharField(source="part.product.sku", read_only=True)
    batch_no = serializers.CharField(source="batch.batch_no", default=None, read_only=True)

    class Meta:
        model = PartStockLot
        fields = ["id", "part", "part_name", "product", "sku", "batch", "batch_no", "on_hand", "unit_cost", "created_at"]
        read_only_fields = fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):
            data.pop("unit_cost", None)
        return data


class PartCountSerializer(serializers.Serializer):
    qty = serializers.IntegerField(min_value=-100000, max_value=100000)
    reason = serializers.CharField(max_length=200)
