from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import Product
from apps.core.permissions import can_see_costs, crud_perms

from . import services
from .models import PartStockLot, StockLot
from .serializers import AdjustSerializer, LotSerializer, MovementSerializer, PartCountSerializer, PartLotSerializer


class StockView(APIView):
    """GET /stock/ : available stock per product (on hand minus reserved), with its low flag (the dashboard rule)
    and, with core.view_costs, the value of what is on hand (#350)."""

    perms_by_action = {"get": "inventory.view_stocklot"}

    def get(self, request):
        value = ExpressionWrapper(F("on_hand") * F("unit_cost"), output_field=DecimalField(max_digits=16, decimal_places=2))
        totals = {
            r["product"]: r
            for r in StockLot.objects.values("product").annotate(
                # names apart from the fields: F("on_hand") inside `value` must read the lot's field
                total_on_hand=Sum("on_hand"), total_reserved=Sum("reserved"), total_value=Sum(value),
                lots=Count("id", filter=Q(on_hand__gt=0)),
            )
        }
        costs = can_see_costs({"request": request})
        rows = []
        for p in Product.objects.filter(active=True, deleted_at__isnull=True).order_by("sku"):
            t = totals.get(p.pk, {})
            on_hand, reserved = t.get("total_on_hand") or 0, t.get("total_reserved") or 0
            row = {
                "product": p.pk, "sku": p.sku, "name": p.name, "tracking_level": p.tracking_level,
                "on_hand": on_hand, "reserved": reserved, "available": on_hand - reserved,
                "reorder_level": p.reorder_level, "lots": t.get("lots") or 0,
                "low": (p.tracking_level == Product.Tracking.BATCH and p.reorder_level > 0
                        and on_hand - reserved < p.reorder_level),
            }
            if costs:
                row["value"] = str((t.get("total_value") or Decimal(0)).quantize(Decimal("0.01")))
            rows.append(row)
        return Response(rows)


class LotViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = StockLot.objects.select_related("product", "batch").order_by("-id")
    serializer_class = LotSerializer
    perms_by_action = {
        **crud_perms("inventory", "stocklot", read_only=True), "movements": "inventory.view_stocklot",
        "adjust": "inventory.adjust_stocklot",
    }

    def get_queryset(self):
        qs = super().get_queryset()
        product = self.request.query_params.get("product")
        if product:
            if not product.isdigit():
                return qs.none()
            qs = qs.filter(product_id=product)
        if self.request.query_params.get("in_stock") == "true":
            qs = qs.filter(on_hand__gt=0)
        return qs

    @action(detail=True, methods=["get"])
    def movements(self, request, pk=None):
        lot = self.get_object()
        return Response(MovementSerializer(lot.movements.select_related("actor", "order_item__order").order_by("occurred_at", "id"), many=True).data)

    @action(detail=True, methods=["post"])
    def adjust(self, request, pk=None):
        data = AdjustSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        lot = services.adjust(actor=request.user, lot=self.get_object(), **data.validated_data)
        return Response(LotSerializer(lot, context={"request": request}).data)



class PartStockViewSet(viewsets.ReadOnlyModelViewSet):
    """Parts stock lots (P1.8): read by production, scrapped or adjusted with a reason."""

    queryset = PartStockLot.objects.select_related("part__product", "batch").order_by("part_id", "created_at", "id")
    serializer_class = PartLotSerializer
    perms_by_action = {"list": "inventory.view_partstocklot", "retrieve": "inventory.view_partstocklot",
                       "scrap": "inventory.adjust_partstocklot", "adjust": "inventory.adjust_partstocklot"}

    def get_queryset(self):
        qs = super().get_queryset()
        for name, field in (("product", "part__product_id"), ("part", "part_id")):
            value = self.request.query_params.get(name)
            if value:
                if not value.isdigit():
                    return qs.none()
                qs = qs.filter(**{field: value})
        if self.request.query_params.get("in_stock") == "true":
            qs = qs.filter(on_hand__gt=0)
        return qs

    @action(detail=True, methods=["post"])
    def scrap(self, request, pk=None):
        data = PartCountSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        lot = services.scrap_parts(actor=request.user, lot=self.get_object(), **data.validated_data)
        return Response(PartLotSerializer(lot, context={"request": request}).data)

    @action(detail=True, methods=["post"])
    def adjust(self, request, pk=None):
        data = PartCountSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        lot = services.adjust_parts(actor=request.user, lot=self.get_object(), **data.validated_data)
        return Response(PartLotSerializer(lot, context={"request": request}).data)
