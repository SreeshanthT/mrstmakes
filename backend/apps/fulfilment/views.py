from django.db.models import F
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.idempotency import idempotent
from apps.core.permissions import crud_perms

from . import services

from .models import LithophaneUnit, Shipment
from .serializers import (
    LithophaneUnitDetailSerializer, LithophaneUnitSerializer, PhotoSerializer, PreviewSerializer, RejectSerializer,
    RestockSerializer, ReturnSerializer, ShipmentDetailSerializer, ShipmentSerializer,
)


def _is_id(value: str) -> bool:
    return value.isascii() and value.isdigit()


class ShipmentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    # Read only: shipments are created by POST /orders/{id}/ship/ and moved by the webhook and actions.
    # NULL ship dates last on every database (Postgres would put them first in a DESC sort).
    queryset = Shipment.objects.select_related("order").order_by(F("shipped_at").desc(nulls_last=True), "-id")
    search_fields = ["awb", "order__order_no"]
    ordering_fields = ["shipped_at", "delivered_at", "status", "awb", "created_at"]
    perms_by_action = {
        **crud_perms("fulfilment", "shipment", read_only=True),
        "mark_return": "fulfilment.mark_return_shipment", "restock": "fulfilment.restock_shipment",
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


class LithophaneViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = LithophaneUnit.objects.select_related("order_item__order").order_by("-id")
    search_fields = ["unit_code", "order_item__order__order_no"]
    ordering_fields = ["created_at", "status", "unit_code", "approved_at"]
    perms_by_action = {
        **crud_perms("fulfilment", "lithophaneunit", read_only=True),
        "photo": "fulfilment.upload_lithophane", "preview": "fulfilment.upload_lithophane",
        "approve": "fulfilment.approve_lithophane", "reject": "fulfilment.reject_lithophane",
    }

    def get_serializer_class(self):
        return LithophaneUnitSerializer if self.action == "list" else LithophaneUnitDetailSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            qs = qs.select_related("quote__size")
        params = self.request.query_params
        if params.get("status"):
            qs = qs.filter(status=params["status"])
        if params.get("order"):
            qs = qs.filter(order_item__order_id=params["order"]) if _is_id(params["order"]) else qs.none()
        if params.get("batch"):
            qs = qs.filter(batch_id=params["batch"]) if _is_id(params["batch"]) else qs.none()
        if params.get("plannable_for"):
            # units the plan screen may put on a plate for this product (rules in production/services.py)
            from apps.production.services import plannable_units

            plannable_for = params["plannable_for"]
            qs = qs.filter(pk__in=plannable_units(plannable_for).values("pk")) if _is_id(plannable_for) else qs.none()
        return qs

    def _answer(self, unit, upload_url=None):
        unit = LithophaneUnit.objects.select_related("order_item__order", "quote__size").get(pk=unit.pk)
        data = LithophaneUnitDetailSerializer(unit).data
        if upload_url:
            data["upload_url"] = upload_url  # PUT the image here with the same Content-Type
        return Response(data)

    @action(detail=True, methods=["post"])
    def photo(self, request, pk=None):
        self.get_object()
        data = PhotoSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        unit, link = services.record_photo(actor=request.user, unit_id=pk, **data.validated_data)
        return self._answer(unit, link)

    @action(detail=True, methods=["post"])
    def preview(self, request, pk=None):
        self.get_object()
        data = PreviewSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        unit, link = services.record_preview(actor=request.user, unit_id=pk, **data.validated_data)
        return self._answer(unit, link)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self.get_object()
        return self._answer(services.approve_unit(actor=request.user, unit_id=pk))

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        self.get_object()
        data = RejectSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._answer(services.reject_unit(actor=request.user, unit_id=pk, **data.validated_data))
