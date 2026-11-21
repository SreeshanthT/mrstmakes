from django.db.models import F
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.idempotency import idempotent
from apps.core.permissions import ANY, OWNER, PACKING, SUPPORT

from . import services

from .models import Shipment
from .serializers import RestockSerializer, ReturnSerializer, ShipmentDetailSerializer, ShipmentSerializer


def _is_id(value: str) -> bool:
    return value.isascii() and value.isdigit()


class ShipmentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    # Read only: shipments are created by POST /orders/{id}/ship/ and moved by the webhook and actions.
    # NULL ship dates last on every database (Postgres would put them first in a DESC sort).
    queryset = Shipment.objects.select_related("order").order_by(F("shipped_at").desc(nulls_last=True), "-id")
    search_fields = ["awb", "order__order_no"]
    ordering_fields = ["shipped_at", "delivered_at", "status", "awb", "created_at"]
    roles_by_action = {
        "list": ANY, "retrieve": ANY,
        "mark_return": {OWNER, PACKING, SUPPORT}, "restock": {OWNER, PACKING},
    }

    def get_serializer_class(self):
        return ShipmentSerializer if self.action == "list" else ShipmentDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("order"):
            qs = qs.filter(order_id=params["order"]) if _is_id(params["order"]) else qs.none()
        return qs

    def _detail(self, shipment):
        shipment = Shipment.objects.select_related("order").get(pk=shipment.pk)
        return Response(ShipmentDetailSerializer(shipment).data)

    @action(detail=True, methods=["post"], url_path="return")
    @idempotent
    def mark_return(self, request, pk=None):
        self.get_object()
        data = ReturnSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._detail(services.return_shipment(actor=request.user, shipment_id=pk, **data.validated_data))

    @action(detail=True, methods=["post"])
    @idempotent
    def restock(self, request, pk=None):
        self.get_object()
        data = RestockSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._detail(services.restock_items(actor=request.user, shipment_id=pk, **data.validated_data))
