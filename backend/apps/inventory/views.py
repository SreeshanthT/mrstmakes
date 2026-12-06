from django.db.models import Sum
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.catalog.models import Product
from apps.core.permissions import crud_perms

from . import services
from .models import PartStockLot, StockLot
from .serializers import AdjustSerializer, LotSerializer, MovementSerializer, PartCountSerializer, PartLotSerializer


class StockView(APIView):
    """GET /stock/ : available stock per product (on hand minus reserved)."""

    perms_by_action = {"get": "inventory.view_stocklot"}

    def get(self, request):
        totals = {
            r["product"]: r
            for r in StockLot.objects.values("product").annotate(on_hand=Sum("on_hand"), reserved=Sum("reserved"))
        }
        rows = []
        for p in Product.objects.filter(active=True, deleted_at__isnull=True).order_by("sku"):
            t = totals.get(p.pk, {"on_hand": 0, "reserved": 0})
            rows.append(
                {
                    "product": p.pk, "sku": p.sku, "name": p.name,
                    "on_hand": t["on_hand"] or 0, "reserved": t["reserved"] or 0,
                    "available": (t["on_hand"] or 0) - (t["reserved"] or 0),
                }
            )
        return Response(rows)


class LotViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = StockLot.objects.select_related("product").order_by("-id")
    serializer_class = LotSerializer
    perms_by_action = {
        **crud_perms("inventory", "stocklot", read_only=True), "movements": "inventory.view_stocklot",
        "adjust": "inventory.adjust_stocklot",
    }

    @action(detail=True, methods=["get"])
    def movements(self, request, pk=None):
        lot = self.get_object()
        return Response(MovementSerializer(lot.movements.order_by("occurred_at", "id"), many=True).data)

    @action(detail=True, methods=["post"])
    def adjust(self, request, pk=None):
        data = AdjustSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        lot = services.adjust(actor=request.user, lot=self.get_object(), **data.validated_data)
        return Response(LotSerializer(lot, context={"request": request}).data)



class PartStockViewSet(viewsets.ReadOnlyModelViewSet):
    """Parts stock lots (P1.8): read by production, scrapped or adjusted with a reason."""

    queryset = PartStockLot.objects.select_related("part", "batch").order_by("part_id", "created_at", "id")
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
