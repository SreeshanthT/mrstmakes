"""Public store answers: only what a customer may see (no costs, no internal ids beyond the size id)."""
from rest_framework import serializers


class LithophaneSizeOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    width_mm = serializers.DecimalField(max_digits=6, decimal_places=1)
    height_mm = serializers.DecimalField(max_digits=6, decimal_places=1)
    orientation = serializers.CharField()
    min_thickness_mm = serializers.DecimalField(max_digits=4, decimal_places=2)
    max_thickness_mm = serializers.DecimalField(max_digits=4, decimal_places=2)
    border_mm = serializers.DecimalField(max_digits=4, decimal_places=1)
    addon_name = serializers.CharField()
    addon_price = serializers.DecimalField(max_digits=10, decimal_places=2)
    from_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)


class LithophaneOptionsSerializer(serializers.Serializer):
    sizes = LithophaneSizeOptionSerializer(many=True)
    turnaround_days = serializers.IntegerField()
    currency = serializers.CharField()


class EstimateRequestSerializer(serializers.Serializer):
    """What the browser measured on its preview (docs/05 "Lithophane geometry", at 0.4 mm per pixel)."""

    size = serializers.IntegerField(min_value=1)
    # any precision (a browser sends raw doubles); rounded to 3 places like the server's stats()
    volume_mm3 = serializers.DecimalField(max_digits=None, decimal_places=None, min_value=0)
    detail_mm = serializers.DecimalField(max_digits=None, decimal_places=None, min_value=0)

    def validate(self, attrs):
        from decimal import ROUND_HALF_UP, Decimal

        for field in ("volume_mm3", "detail_mm"):
            if attrs[field].adjusted() > 9:  # far beyond any panel; keeps huge numbers out of the maths
                raise serializers.ValidationError({field: ["Too large."]})
            attrs[field] = attrs[field].quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
        return attrs


class EstimateSerializer(serializers.Serializer):
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    eta_days = serializers.IntegerField()
    currency = serializers.CharField()
