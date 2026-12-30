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
    from_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)


class LithophaneOptionsSerializer(serializers.Serializer):
    sizes = LithophaneSizeOptionSerializer(many=True)
    turnaround_days = serializers.IntegerField()
    currency = serializers.CharField()
    on_sale = serializers.BooleanField()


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
    design = QuoteSizeSerializer(allow_null=True)  # {id, name} of a ready-made design, else null
    est_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    final_price = serializers.DecimalField(max_digits=12, decimal_places=2, allow_null=True)
    needs_acceptance = serializers.BooleanField()
    expires_at = serializers.DateTimeField()
    preview_url = serializers.CharField(allow_null=True)
    message = serializers.CharField(allow_blank=True)


# ---- checkout ---------------------------------------------------------------------------------------------

class AddressSerializer(serializers.Serializer):
    line1 = serializers.CharField(max_length=200)
    line2 = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    city = serializers.CharField(max_length=80)
    state = serializers.CharField(max_length=80)
    pin = serializers.RegexField(r"^[1-9][0-9]{5}$", error_messages={"invalid": "A 6-digit PIN code."})


class ShipToSerializer(serializers.Serializer):
    """Who and where a parcel goes: at checkout and in an account's address book (#337)."""

    name = serializers.CharField(max_length=120)
    phone = serializers.CharField(max_length=20)
    address = AddressSerializer()

    def validate_name(self, value):
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("This field may not be blank.")
        return value

    def validate_phone(self, value):
        """An Indian mobile number, stored as its 10 digits (+91, a leading 0, spaces and dashes dropped)."""
        import re

        digits = re.sub(r"[\s\-()]", "", value)
        digits = re.sub(r"^(\+?91|0)(?=\d{10}$)", "", digits)
        if not re.fullmatch(r"[6-9]\d{9}", digits):
            raise serializers.ValidationError("A 10-digit Indian mobile number.")
        return digits

    def validate_address(self, value):
        """Stored the way the admin panel writes it (docs/05 "customer"): only the lines filled in. Always the whole
        address, also in a partial change of an address-book row."""
        missing = [k for k in ("line1", "city", "state", "pin") if k not in value]
        if missing:
            raise serializers.ValidationError({k: "This field is required." for k in missing})
        clean = {k: " ".join(str(v).split()) for k, v in value.items()}
        address = {"line1": clean["line1"], "city": clean["city"], "state": clean["state"], "pincode": clean["pin"]}
        if clean.get("line2"):
            address["line2"] = clean["line2"]
        for key in ("line1", "city", "state"):
            if not address[key]:
                raise serializers.ValidationError({key: "This field may not be blank."})
        return address


class StoreOrderCreateSerializer(ShipToSerializer):
    """The email is the signed-in account's (#337): one sent is ignored."""

    quote = serializers.UUIDField()
    photo_consent = serializers.BooleanField()
    turnstile_token = serializers.CharField(max_length=2048, allow_blank=True)

    def validate_photo_consent(self, value):
        if value is not True:
            raise serializers.ValidationError("We need your consent to use the photo for your lithophane.")
        return value


class AddressBookSerializer(ShipToSerializer):
    """An address in the book: read as it is stored, written as at checkout."""

    is_default = serializers.BooleanField(required=False)


class CheckoutPrefillSerializer(serializers.Serializer):
    name = serializers.CharField()
    email = serializers.CharField()
    contact = serializers.CharField()


class ContactSerializer(serializers.Serializer):
    whatsapp = serializers.CharField(allow_blank=True)
    instagram = serializers.CharField(allow_blank=True)


class StoreCheckoutSerializer(serializers.Serializer):
    order_no = serializers.CharField()
    public_token = serializers.UUIDField()
    status = serializers.CharField()
    payment_status = serializers.CharField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    payment_mode = serializers.CharField()
    contact = ContactSerializer()
    razorpay_order_id = serializers.CharField()
    key_id = serializers.CharField(allow_blank=True)
    amount = serializers.IntegerField()
    currency = serializers.CharField()
    prefill = CheckoutPrefillSerializer()


class StoreOrderStatusSerializer(serializers.Serializer):
    order_no = serializers.CharField()
    status = serializers.CharField()
    payment_status = serializers.CharField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    placed_at = serializers.DateTimeField()
    payment_mode = serializers.CharField()
    contact = ContactSerializer(allow_null=True)
    unpaid_days = serializers.IntegerField(allow_null=True)


class DesignQuoteCreateSerializer(serializers.Serializer):
    design = serializers.IntegerField(min_value=1)
    size = serializers.IntegerField(min_value=1)
    turnstile_token = serializers.CharField(max_length=2048, allow_blank=True)


class StoreDesignSizeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    width_mm = serializers.DecimalField(max_digits=6, decimal_places=1)
    height_mm = serializers.DecimalField(max_digits=6, decimal_places=1)
    orientation = serializers.CharField()
    addon_name = serializers.CharField(allow_blank=True)


class StoreDesignStockSerializer(serializers.Serializer):
    sku = serializers.CharField()
    available = serializers.IntegerField()


class StoreDesignPriceSerializer(serializers.Serializer):
    size = StoreDesignSizeSerializer()
    price = serializers.DecimalField(max_digits=12, decimal_places=2)
    # printed ahead and in stock at this size (#362), else null: printed to order
    stock = StoreDesignStockSerializer(allow_null=True, required=False)


class StoreDesignSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    image_url = serializers.CharField()
    sizes = StoreDesignPriceSerializer(many=True)
    print_days = serializers.IntegerField(required=False)



class StoreShowcaseSerializer(serializers.ModelSerializer):
    """A home page workshop card for staff (docs/06 "/store-showcase/"). The image key never appears."""

    image_url = serializers.SerializerMethodField()

    class Meta:
        from .models import StoreShowcase

        model = StoreShowcase
        fields = ["id", "title", "text", "link", "badge", "sort", "active", "image_url", "created_at", "updated_at"]
        read_only_fields = ["created_at", "updated_at"]

    def get_image_url(self, item):
        from apps.core import storage

        return storage.download_url(item.image_key, 300) if item.image_key else None


# ---- customer accounts (#337) ----------------------------------------------------------------------------------

class AccountSerializer(serializers.Serializer):
    email = serializers.EmailField(read_only=True)
    name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    has_password = serializers.SerializerMethodField()

    def get_has_password(self, account):
        return bool(account.password)

    def validate_phone(self, value):
        return ShipToSerializer().validate_phone(value) if value.strip() else ""


class CodeRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    turnstile_token = serializers.CharField(max_length=2048, allow_blank=True)


class CodeVerifySerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    code = serializers.CharField(max_length=12)


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(max_length=256, trim_whitespace=False)


class PasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(max_length=256, required=False, allow_blank=True, trim_whitespace=False)
    new_password = serializers.CharField(max_length=256, trim_whitespace=False)


def stored_address(address) -> dict:
    """An address-book row as the store reads it (the same keys it sends)."""
    return {"id": address.pk, "name": address.name, "phone": address.phone, "is_default": address.is_default,
            "address": {"line1": address.line1, "line2": address.line2, "city": address.city,
                        "state": address.state, "pin": address.pincode}}


class AccountOrderSerializer(serializers.Serializer):
    order_no = serializers.CharField()
    public_token = serializers.UUIDField()
    placed_at = serializers.DateTimeField()
    status = serializers.CharField()
    payment_status = serializers.CharField()
    payment_mode = serializers.CharField()
    total = serializers.DecimalField(max_digits=12, decimal_places=2)
    items = serializers.ListField(child=serializers.DictField())
    shipments = serializers.ListField(child=serializers.DictField())


# ---- cart and wishlist (#339) ----------------------------------------------------------------------------------

class CartAddSerializer(serializers.Serializer):
    product = serializers.CharField(max_length=40, required=False)
    qty = serializers.IntegerField(min_value=1, max_value=20, default=1)
    quote = serializers.UUIDField(required=False)


class CartQtySerializer(serializers.Serializer):
    qty = serializers.IntegerField(min_value=1, max_value=20)


class CartMergeSerializer(serializers.Serializer):
    lines = serializers.ListField(child=serializers.DictField(), max_length=30)


class CartCheckoutSerializer(ShipToSerializer):
    """The ship-to of the whole cart; the consent covers the photos and the terms."""

    photo_consent = serializers.BooleanField()
    turnstile_token = serializers.CharField(max_length=2048, allow_blank=True)
    # the total the customer saw: the order is refused when the cart now costs something else
    total = serializers.DecimalField(max_digits=12, decimal_places=2)

    def validate_photo_consent(self, value):
        if value is not True:
            raise serializers.ValidationError("Please agree to the terms (and the use of your photos) to order.")
        return value


class WishlistAddSerializer(serializers.Serializer):
    product = serializers.CharField(max_length=40, required=False)
    honeycomb_design = serializers.IntegerField(min_value=1, required=False)
