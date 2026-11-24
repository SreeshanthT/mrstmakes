from decimal import Decimal

from rest_framework import serializers

from apps.catalog.models import FilamentSpool, Printer, Product
from apps.core.permissions import context_is_owner

from .models import PrintBatch


class BatchSerializer(serializers.ModelSerializer):
    lithophane_units = serializers.SlugRelatedField(many=True, read_only=True, slug_field="unit_code")

    class Meta:
        model = PrintBatch
        fields = [
            "id", "batch_no", "printer", "product", "qty_planned", "qty_good", "qty_rejected",
            "status", "started_at", "ended_at", "electricity_rate", "filament_cost", "electricity_cost",
            "wear_rate", "wear_cost",
            "lithophane_units",
        ]
        read_only_fields = [f for f in fields if f not in ("printer", "product", "qty_planned")]

    COST_FIELDS = ("electricity_rate", "filament_cost", "electricity_cost", "wear_rate", "wear_cost")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not context_is_owner(self.context):  # the wear rate would reveal the printer's cost
            for name in self.COST_FIELDS:
                data.pop(name, None)
        return data


class BatchCreateSerializer(serializers.Serializer):
    printer = serializers.PrimaryKeyRelatedField(queryset=Printer.objects.all())
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    qty_planned = serializers.IntegerField(min_value=1, required=False)  # from the units for lithophanes
    lithophane_units = serializers.ListField(
        child=serializers.IntegerField(min_value=1), required=False, allow_empty=False, max_length=200
    )


class SpoolUsageSerializer(serializers.Serializer):
    spool_id = serializers.PrimaryKeyRelatedField(queryset=FilamentSpool.objects.all(), source="spool")
    grams_used = serializers.DecimalField(max_digits=8, decimal_places=2, min_value=Decimal("0.01"))


class FinishSerializer(serializers.Serializer):
    ended_at = serializers.DateTimeField()
    spools = SpoolUsageSerializer(many=True)


class QcSerializer(serializers.Serializer):
    # counted QC (batch products) ...
    qty_good = serializers.IntegerField(min_value=0, required=False)
    qty_rejected = serializers.IntegerField(min_value=0, required=False)
    location = serializers.CharField(required=False, allow_blank=True, default="")
    # ... or unit by unit (lithophane batches): the units that failed; the rest passed
    rejected_units = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False,
                                           max_length=200)
