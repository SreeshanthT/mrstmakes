from rest_framework import serializers

from apps.core.permissions import can_see_costs

from .models import FilamentSpool, Printer, Product


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        exclude = ["deleted_at"]
        read_only_fields = ["created_at", "updated_at"]


class PrinterSerializer(serializers.ModelSerializer):
    class Meta:
        model = Printer
        fields = "__all__"
        read_only_fields = ["status", "created_at", "updated_at"]  # status changes only through batches

    def validate(self, attrs):
        def value(name):
            if name in attrs:
                return attrs[name]
            if self.instance is not None:
                return getattr(self.instance, name)
            return Printer._meta.get_field(name).get_default()

        errors = Printer.cost_errors(value("purchase_cost"), value("resale_value"), value("parts_budget"))
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):  # printer costs need core.view_costs, like every other cost figure
            for name in Printer.COST_FIELDS:
                data.pop(name, None)
        return data


class FilamentSpoolSerializer(serializers.ModelSerializer):
    class Meta:
        model = FilamentSpool
        fields = "__all__"
        read_only_fields = ["grams_left", "created_at", "updated_at"]  # reduced only by batch usage

    def create(self, validated_data):
        validated_data["grams_left"] = validated_data["grams_initial"]
        return super().create(validated_data)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):  # entered when a spool is added, read back only with core.view_costs
            data.pop("cost_per_kg", None)
        return data
