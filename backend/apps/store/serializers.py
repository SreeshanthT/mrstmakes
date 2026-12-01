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


class QuoteCreateSerializer(serializers.Serializer):
    size = serializers.IntegerField(min_value=1)
    params = serializers.JSONField(required=False, default=dict)
    volume_mm3 = serializers.DecimalField(max_digits=None, decimal_places=None, min_value=0)
    detail_mm = serializers.DecimalField(max_digits=None, decimal_places=None, min_value=0)
    photo_content_type = serializers.ChoiceField(choices=["image/jpeg", "image/png", "image/webp"])
    preview_content_type = serializers.ChoiceField(choices=["image/jpeg", "image/png", "image/webp"])
    consent = serializers.BooleanField()
    turnstile_token = serializers.CharField(max_length=2048, allow_blank=True)

    def validate_params(self, value):
        """The customer's adjustments: {"crop": [x, y, width, height] in photo pixels, "brightness": -1..1,
        "contrast": 0..4}, every key optional and nothing else."""
        import math

        def number(v):
            return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

        problems = []
        if not isinstance(value, dict):
            raise serializers.ValidationError("An object with crop, brightness and contrast.")
        extra = set(value) - {"crop", "brightness", "contrast"}
        if extra:
            problems.append(f"Unknown keys: {', '.join(sorted(extra))}.")
        crop = value.get("crop")
        if crop is not None and not (isinstance(crop, list) and len(crop) == 4 and all(number(c) and c >= 0 for c in crop)
                                     and crop[2] > 0 and crop[3] > 0 and max(crop) <= 100_000):
            problems.append("crop is [x, y, width, height] in photo pixels.")
        if "brightness" in value and not (number(value["brightness"]) and -1 <= value["brightness"] <= 1):
            problems.append("brightness is a number from -1 to 1.")
        if "contrast" in value and not (number(value["contrast"]) and 0 < value["contrast"] <= 4):
            problems.append("contrast is a number above 0, at most 4.")
        if problems:
            raise serializers.ValidationError(problems)
        return value

    def validate_consent(self, value):
        if value is not True:
            raise serializers.ValidationError("We need your consent to use the photo for this order.")
        return value

    validate = EstimateRequestSerializer.validate  # rounds volume and detail like the estimate


class QuoteCreatedSerializer(serializers.Serializer):
    token = serializers.UUIDField()
    photo_upload_url = serializers.CharField()
    preview_upload_url = serializers.CharField()
    est_price = serializers.DecimalField(max_digits=12, decimal_places=2)
    expires_at = serializers.DateTimeField()


class QuoteSizeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class QuoteSerializer(serializers.Serializer):
    token = serializers.UUIDField()
    status = serializers.CharField()
    size = QuoteSizeSerializer()
    est_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    final_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    needs_acceptance = serializers.BooleanField()
    expires_at = serializers.DateTimeField()
    preview_url = serializers.CharField(allow_null=True)
    message = serializers.CharField(allow_blank=True)
