from django.db.models import Max
from rest_framework import serializers

from apps.catalog.models import Product
from apps.core.permissions import can_see_costs

from .models import Channel, ChannelListing, Customer, OrderItem, SalesOrder
from .services import MANUAL_METHODS, MAX_REFERENCE


class ChannelSerializer(serializers.ModelSerializer):
    class Meta:
        model = Channel
        fields = "__all__"
        read_only_fields = ["created_at", "updated_at"]
        extra_kwargs = {"commission_pct": {"min_value": 0, "max_value": 100}}

    # Webhooks and imports find a channel by code, so code and kind are fixed once created.
    FIXED_AFTER_CREATE = ("code", "kind")

    def validate(self, attrs):
        if self.instance is not None:
            changed = {
                f: "Cannot be changed after the channel is created"
                for f in self.FIXED_AFTER_CREATE
                if f in attrs and attrs[f] != getattr(self.instance, f)
            }
            if changed:
                raise serializers.ValidationError(changed)
        return attrs


class ListingSerializer(serializers.ModelSerializer):
    sku = serializers.CharField(source="product.sku", read_only=True)
    channel_code = serializers.CharField(source="channel.code", read_only=True)
    qty_to_push = serializers.SerializerMethodField()
    needs_push = serializers.SerializerMethodField()

    def _to_push(self, listing):
        from . import services

        available = self.context.get("available", {}).get(listing.product_id)
        return services.qty_to_push(listing, available=available, buffer=self.context.get("buffer"))

    def get_qty_to_push(self, listing):
        return self._to_push(listing)

    def get_needs_push(self, listing):
        from . import services

        return services.needs_push(listing, self._to_push(listing))

    class Meta:
        model = ChannelListing
        fields = [
            "id", "product", "sku", "channel", "channel_code", "external_id", "price", "qty_pushed", "qty_to_push",
            "needs_push", "last_synced_at", "created_at", "updated_at",
        ]
        read_only_fields = ["qty_pushed", "last_synced_at", "created_at", "updated_at"]
        extra_kwargs = {"price": {"min_value": 0}}
        # The service answers a duplicate (product, channel) with 409 duplicate_listing, not a 400.
        validators = []

    def validate(self, attrs):
        if self.instance is not None:
            changed = {
                f: "Cannot be changed; create a new listing instead"
                for f in ("product", "channel")
                if f in attrs and attrs[f] != getattr(self.instance, f)
            }
            if changed:
                raise serializers.ValidationError(changed)
            attrs.pop("product", None)
            attrs.pop("channel", None)
        return attrs


class CustomerSerializer(serializers.ModelSerializer):
    # a store account's customer (#337): whether, never which account, its codes or password
    has_account = serializers.SerializerMethodField()
    # annotated by the view (#352); absent on a customer just made or saved through a service
    orders_count = serializers.SerializerMethodField()
    last_order_at = serializers.SerializerMethodField()

    def get_has_account(self, customer):
        return customer.store_account_id is not None

    def get_orders_count(self, customer):
        if hasattr(customer, "orders_count"):
            return customer.orders_count
        return customer.orders.count()

    def get_last_order_at(self, customer):
        if hasattr(customer, "last_order_at"):
            last = customer.last_order_at
        else:
            last = customer.orders.aggregate(m=Max("placed_at"))["m"]
        return serializers.DateTimeField().to_representation(last) if last else None

    class Meta:
        model = Customer
        exclude = ["store_account"]
        read_only_fields = ["created_at", "updated_at"]


class OrderItemInputSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.all())
    qty = serializers.IntegerField(min_value=1, max_value=10000)
    # Leave out to use the channel listing price, else the product base price. GST-exclusive.
    unit_price = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False)
    gst_rate = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=0, max_value=100, required=False)


class OrderCreateSerializer(serializers.Serializer):
    channel = serializers.PrimaryKeyRelatedField(queryset=Channel.objects.all())
    channel_order_ref = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    customer = serializers.PrimaryKeyRelatedField(queryset=Customer.objects.all())
    items = OrderItemInputSerializer(many=True, allow_empty=False)
    shipping_fee = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, default=0)
    payment_status = serializers.ChoiceField(choices=SalesOrder.Payment.choices, default=SalesOrder.Payment.PENDING)
    placed_at = serializers.DateTimeField(required=False)

    def validate_items(self, items):
        products = [i["product"].pk for i in items]
        if len(products) != len(set(products)):
            raise serializers.ValidationError("Each product can appear only once; set its qty instead.")
        return items


class OrderItemSerializer(serializers.ModelSerializer):
    sku = serializers.CharField(source="product.sku", read_only=True)
    # what packing reads (#341): the product's name and whether the line is picked from stock or made to order
    name = serializers.CharField(source="product.name", read_only=True)
    from_stock = serializers.SerializerMethodField()
    print = serializers.SerializerMethodField()

    class Meta:
        model = OrderItem
        fields = ["id", "product", "sku", "name", "from_stock", "qty", "unit_price", "gst_rate", "unit_cost",
                  "store_quote", "print"]
        read_only_fields = ["store_quote"]  # set only by the website checkout

    def get_from_stock(self, item):
        return item.product.tracking_level == Product.Tracking.BATCH

    def get_print(self, item):
        """A made-to-order line's print (#334): what was sliced for it (grams, minutes, panels, the profile versions)
        and, with core.view_costs, the price steps saved when it was priced and the price it sold at. None for a
        stocked line or a quote never sliced."""
        from apps.production.models import SlicerProfileVersion
        from apps.store.services import _profile_versions

        quote = item.store_quote or item.honeycomb_quote
        if quote is None or quote.final_grams is None:
            return None
        lithophane = item.store_quote_id is not None
        # the profile versions of every line, read once per answer
        found = self.context.setdefault("_profile_versions", {})
        ids = [pk for pk in (quote.slice_profiles or {}).values()
               if isinstance(pk, int) and not isinstance(pk, bool) and pk not in found]
        if ids:
            found.update(SlicerProfileVersion.objects.select_related("profile").in_bulk(ids))
        out = {"kind": "lithophane" if lithophane else "honeycomb",
               "size": (quote.size.name if lithophane else (quote.frame.name if quote.frame else "")),
               "style": None if lithophane else (quote.settings or {}).get("style", "honeycomb"),
               "grams": str(quote.final_grams), "minutes": quote.final_minutes,
               "panels": 1 if lithophane else (quote.frame_spec or {}).get("panels", 1),
               "profiles": _profile_versions(quote.slice_profiles, found)}
        if can_see_costs(self.context):
            out |= {"price_steps": quote.price_steps or None, "sold_at": str(quote.final_price)}
        return out

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if not can_see_costs(self.context):  # the cost snapshot taken at ship time needs core.view_costs
            data.pop("unit_cost", None)
        return data


class OrderSerializer(serializers.ModelSerializer):
    channel_code = serializers.CharField(source="channel.code", read_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    customer_has_account = serializers.SerializerMethodField()

    def get_customer_has_account(self, order):
        return order.customer.store_account_id is not None  # the customer is joined with the order (views)

    class Meta:
        model = SalesOrder
        fields = [
            "id", "order_no", "channel", "channel_code", "channel_order_ref", "customer", "customer_name",
            "customer_has_account",
            "status", "subtotal", "shipping_fee", "gst_amount", "total", "payment_status", "payment_mode",
            "payment_method", "placed_at", "paid_at", "created_at", "updated_at",
        ]
        read_only_fields = fields


class RecordPaymentSerializer(serializers.Serializer):
    """POST /orders/{id}/record-payment/: a payment staff collected outside the app."""
    method = serializers.ChoiceField(choices=MANUAL_METHODS)
    reference = serializers.CharField(max_length=MAX_REFERENCE, required=False, allow_blank=True, default="")
    paid_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class OrderDetailSerializer(OrderSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    shipments = serializers.SerializerMethodField()

    class Meta(OrderSerializer.Meta):
        fields = OrderSerializer.Meta.fields + ["payment_ref", "payment_id", "public_token", "items", "shipments"]
        read_only_fields = fields

    def get_shipments(self, order):
        from apps.fulfilment.serializers import ShipmentSummarySerializer

        from django.db.models import F

        shipments = order.shipments.order_by(F("shipped_at").desc(nulls_last=True), "-id")
        return ShipmentSummarySerializer(shipments, many=True).data


class MarkPushedSerializer(serializers.Serializer):
    # exactly the figure entered on the marketplace (the shown qty_to_push may have changed since)
    qty = serializers.IntegerField(min_value=0, max_value=100000)
