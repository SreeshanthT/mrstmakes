from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.idempotency import idempotent

from apps.core.permissions import ANY, OWNER, PACKING, SUPPORT
from apps.core.viewsets import NoDeleteViewSet

from . import services
from .models import Channel, ChannelListing, Customer, SalesOrder
from .serializers import (
    ChannelSerializer, CustomerSerializer, ListingSerializer, MarkPushedSerializer, OrderCreateSerializer,
    OrderDetailSerializer,
    OrderSerializer,
)


def _is_id(value: str) -> bool:
    return value.isascii() and value.isdigit()


class ChannelViewSet(NoDeleteViewSet):
    queryset = Channel.objects.order_by("code")
    serializer_class = ChannelSerializer
    search_fields = ["code"]
    roles_by_action = {"*": {OWNER}}

    def perform_create(self, serializer):
        serializer.instance = services.create_channel(actor=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.update_channel(
            actor=self.request.user, channel_id=serializer.instance.pk, **serializer.validated_data
        )


class ListingViewSet(NoDeleteViewSet):
    queryset = ChannelListing.objects.select_related("product", "channel").order_by("product__sku", "channel__code")
    serializer_class = ListingSerializer
    search_fields = ["product__sku", "product__name", "external_id"]
    roles_by_action = {"*": {OWNER}}

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get("channel"):
            channel = params["channel"]
            qs = qs.filter(channel_id=channel) if _is_id(channel) else qs.filter(channel__code=channel)
        if params.get("product"):
            qs = qs.filter(product_id=params["product"]) if _is_id(params["product"]) else qs.none()
        if self.action == "list" and params.get("needs_push") in ("true", "1"):
            context = self.get_serializer_context()
            qs = qs.filter(pk__in=[
                listing.pk for listing in qs
                if ListingSerializer(listing, context=context).data["needs_push"]
            ])
        return qs

    def get_serializer_context(self):
        """One grouped stock query and one settings read per request, not one per listing."""
        from apps.inventory.services import available_by_product

        context = super().get_serializer_context()
        if self.action in ("list", "retrieve", "mark_pushed") and "available" not in context:
            if not hasattr(self, "_stock_context"):
                product_ids = set(ChannelListing.objects.values_list("product_id", flat=True))
                self._stock_context = {"available": available_by_product(product_ids),
                                       "buffer": services.stock_buffer()}
            context.update(self._stock_context)
        return context

    @action(detail=True, methods=["post"], url_path="mark-pushed")
    def mark_pushed(self, request, pk=None):
        self.get_object()
        data = MarkPushedSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        listing = services.mark_pushed(actor=request.user, listing_id=pk, **data.validated_data)
        return Response(ListingSerializer(listing, context=self.get_serializer_context()).data)

    @action(detail=False, methods=["get"], url_path="price-suggestion")
    def price_suggestion(self, request):
        from rest_framework.exceptions import ValidationError

        from apps.catalog.models import Product

        params, missing = request.query_params, {}
        product = channel = None
        for name, model in (("product", Product), ("channel", Channel)):
            value = params.get(name, "")
            obj = model.objects.filter(pk=value).first() if _is_id(value) else None
            if obj is None:
                missing[name] = ["A valid id is required."]
            elif name == "product":
                product = obj
            else:
                channel = obj
        if missing:
            raise ValidationError(missing)
        steps = services.suggest_price(product, channel)
        return Response(
            {"product": product.pk, "channel": channel.pk,
             **{k: (f"{v:.2f}" if not isinstance(v, str) else v) for k, v in steps.items()}}
        )

    def perform_create(self, serializer):
        serializer.instance = services.create_listing(actor=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.update_listing(
            actor=self.request.user, listing_id=serializer.instance.pk, **serializer.validated_data
        )


class CustomerViewSet(NoDeleteViewSet):
    queryset = Customer.objects.order_by("name", "id")
    serializer_class = CustomerSerializer
    search_fields = ["name", "phone", "email"]
    roles_by_action = {"*": {OWNER, SUPPORT}}

    def perform_create(self, serializer):
        serializer.instance = services.create_customer(actor=self.request.user, **serializer.validated_data)

    def perform_update(self, serializer):
        serializer.instance = services.update_customer(
            actor=self.request.user, customer_id=serializer.instance.pk, **serializer.validated_data
        )


class OrderViewSet(
    mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet
):
    # No update or delete: order status changes only through actions (confirm, cancel, ship).
    queryset = SalesOrder.objects.select_related("channel", "customer").order_by("-placed_at", "-id")
    search_fields = ["order_no", "channel_order_ref", "customer__name"]
    roles_by_action = {
        "list": ANY, "retrieve": ANY, "create": {OWNER, SUPPORT}, "confirm": {OWNER, SUPPORT}, "cancel": {OWNER, SUPPORT},
        "ship": {OWNER, PACKING},
    }

    def get_serializer_class(self):
        return OrderSerializer if self.action == "list" else OrderDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "retrieve":
            qs = qs.prefetch_related("items__product")
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("channel"):
            channel = params["channel"]
            qs = qs.filter(channel_id=channel) if _is_id(channel) else qs.filter(channel__code=channel)
        return qs

    def create(self, request, *args, **kwargs):
        data = OrderCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        order = services.create_order(actor=request.user, **data.validated_data)
        return Response(OrderDetailSerializer(order).data, status=201)

    def _detail(self, order):
        order = SalesOrder.objects.select_related("channel", "customer").prefetch_related("items__product").get(
            pk=order.pk
        )
        return Response(OrderDetailSerializer(order).data)

    @action(detail=True, methods=["post"])
    @idempotent
    def confirm(self, request, pk=None):
        self.get_object()  # 404 for an unknown order
        return self._detail(services.confirm_order(actor=request.user, order_id=pk))

    @action(detail=True, methods=["post"])
    @idempotent
    def cancel(self, request, pk=None):
        self.get_object()
        return self._detail(services.cancel_order(actor=request.user, order_id=pk))

    @action(detail=True, methods=["post"])
    @idempotent
    def ship(self, request, pk=None):
        from apps.fulfilment import services as fulfilment
        from apps.fulfilment.serializers import ShipmentSerializer, ShipSerializer

        self.get_object()
        data = ShipSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        shipment = fulfilment.ship_order(actor=request.user, order_id=pk, **data.validated_data)
        # No label_url here: this answer may be replayed for 24 h (Idempotency-Key) and the link expires.
        # Fetch GET /shipments/{id}/ for a fresh link.
        return Response(ShipmentSerializer(shipment).data, status=201)
