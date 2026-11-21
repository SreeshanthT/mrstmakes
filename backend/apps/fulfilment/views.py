from django.db.models import F
from rest_framework import mixins, viewsets

from apps.core.permissions import ANY

from .models import Shipment
from .serializers import ShipmentDetailSerializer, ShipmentSerializer


def _is_id(value: str) -> bool:
    return value.isascii() and value.isdigit()


class ShipmentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    # Read only: shipments are created by POST /orders/{id}/ship/ and moved by the webhook and actions.
    # NULL ship dates last on every database (Postgres would put them first in a DESC sort).
    queryset = Shipment.objects.select_related("order").order_by(F("shipped_at").desc(nulls_last=True), "-id")
    search_fields = ["awb", "order__order_no"]
    ordering_fields = ["shipped_at", "delivered_at", "status", "awb", "created_at"]
    roles_by_action = {"list": ANY, "retrieve": ANY}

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
