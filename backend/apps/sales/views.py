from django.db.models import Count, Max
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.idempotency import idempotent

from apps.core.permissions import VIEW_COSTS, crud_perms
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



# an order's lines with what the order page shows of them (#334): the product, and a quote's size or frame
ORDER_ITEM_PREFETCH = ("items__product", "items__store_quote__size", "items__honeycomb_quote__frame")

class ChannelViewSet(NoDeleteViewSet):
    queryset = Channel.objects.order_by("code")
    serializer_class = ChannelSerializer
    search_fields = ["code"]
    perms_by_action = crud_perms("sales", "channel")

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
    perms_by_action = {
        **crud_perms("sales", "channellisting"), "mark_pushed": "sales.change_channellisting",
        "price_suggestion": ("sales.view_channellisting", VIEW_COSTS),
    }

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get("channel"):
            channel = params["channel"]
            qs = qs.filter(channel_id=channel) if _is_id(channel) else qs.filter(channel__code=channel)
        if params.get("product"):
            qs = qs.filter(product_id=params["product"]) if _is_id(params["product"]) else qs.none()
        self._stock_context = self._stock_for(qs)
        if self.action == "list" and params.get("needs_push") in ("true", "1"):
            available, buffer = self._stock_context["available"], self._stock_context["buffer"]
            qs = qs.filter(pk__in=[
                listing.pk for listing in qs
                if services.needs_push(listing, services.qty_to_push(listing, available.get(listing.product_id), buffer))
            ])
        return qs

    def _stock_for(self, qs):
        """One grouped stock query for these listings' products and one settings read, not one per listing.
        Reading the buffer here, before any write, means a bad setting is refused before anything is saved."""
        from apps.inventory.services import available_by_product

        buffer = services.stock_buffer()
        return {"available": available_by_product(set(qs.values_list("product_id", flat=True))), "buffer": buffer}

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if not hasattr(self, "_stock_context"):
            self._stock_context = self._stock_for(super().get_queryset())
        context.update(self._stock_context)
        return context

    def perform_create(self, serializer):
        listing = services.create_listing(actor=self.request.user, **serializer.validated_data)
        self._stock_context = self._stock_for(ChannelListing.objects.filter(pk=listing.pk))
        serializer.instance = listing

    @action(detail=True, methods=["post"], url_path="mark-pushed")
    def mark_pushed(self, request, pk=None):
        self.get_object()  # reads the buffer setting first (409 before any write)
        data = MarkPushedSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        listing = services.mark_pushed(actor=request.user, listing_id=pk, **data.validated_data)
        self._stock_context = self._stock_for(ChannelListing.objects.filter(pk=listing.pk))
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

    def perform_update(self, serializer):
        serializer.instance = services.update_listing(
            actor=self.request.user, listing_id=serializer.instance.pk, **serializer.validated_data
        )


class CustomerViewSet(NoDeleteViewSet):
    # how many orders and the newest, for the panel's Customers screen (#352)
    queryset = (Customer.objects.annotate(orders_count=Count("orders"), last_order_at=Max("orders__placed_at"))
                .order_by("name", "id"))
    serializer_class = CustomerSerializer
    search_fields = ["name", "phone", "email"]
    perms_by_action = crud_perms("sales", "customer")

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        # other values are ignored, like the order list's status filter
        if params.get("has_account") in ("true", "false"):
            qs = qs.filter(store_account__isnull=params["has_account"] == "false")
        if params.get("active") in ("true", "false"):
            qs = qs.filter(active=params["active"] == "true")
        return qs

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
    perms_by_action = {
        **crud_perms("sales", "salesorder", read_only=True), "create": "sales.add_salesorder",
        "confirm": "sales.confirm_salesorder", "cancel": "sales.cancel_salesorder", "ship": "sales.ship_salesorder",
        "record_payment": "sales.record_payment_salesorder",
    }

    def get_serializer_class(self):
        return OrderSerializer if self.action == "list" else OrderDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "retrieve":
            qs = qs.prefetch_related(*ORDER_ITEM_PREFETCH)
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("customer"):
            customer = params["customer"]
            qs = qs.filter(customer_id=customer) if _is_id(customer) else qs.none()
        if params.get("channel"):
            channel = params["channel"]
            qs = qs.filter(channel_id=channel) if _is_id(channel) else qs.filter(channel__code=channel)
        return qs

    def create(self, request, *args, **kwargs):
        data = OrderCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        order = services.create_order(actor=request.user, **data.validated_data)
        return Response(OrderDetailSerializer(order, context=self.get_serializer_context()).data, status=201)

    def _detail(self, order):
        order = SalesOrder.objects.select_related("channel", "customer").prefetch_related(*ORDER_ITEM_PREFETCH).get(
            pk=order.pk
        )
        return Response(OrderDetailSerializer(order, context=self.get_serializer_context()).data)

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

    @action(detail=True, methods=["post"], url_path="record-payment")
    @idempotent
    def record_payment(self, request, pk=None):
        from .serializers import RecordPaymentSerializer

        from rest_framework.exceptions import PermissionDenied

        order = self.get_object()
        # recording the payment of a new order confirms it: that needs the confirm permission as well
        if order.status == SalesOrder.Status.NEW and not request.user.has_perm("sales.confirm_salesorder"):
            raise PermissionDenied("Recording this payment confirms the order, which your role cannot do.")
        data = RecordPaymentSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        order, result = services.record_manual_payment(actor=request.user, order_id=pk, **data.validated_data)
        response = self._detail(order)
        response.data["payment_result"] = result  # "confirmed", "paid" (was confirmed already), "paid_not_confirmed"
        return response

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
