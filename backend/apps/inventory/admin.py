from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import PartStockLot, PartStockMovement, StockLot, StockMovement, StockReservation


@admin.register(StockLot)
class StockLotAdmin(ReadOnlyAdmin):
    # stock changes only through inventory/services.py
    list_display = ["id", "product", "batch", "on_hand", "reserved", "location", "unit_cost", "created_at"]
    list_filter = ["location"]
    search_fields = ["product__sku", "batch__batch_no"]


@admin.register(StockMovement)
class StockMovementAdmin(ReadOnlyAdmin):
    list_display = ["occurred_at", "lot", "movement_type", "qty", "order_item", "actor", "reason"]
    list_filter = ["movement_type"]
    search_fields = ["lot__product__sku", "lot__batch__batch_no", "order_item__order__order_no"]
    date_hierarchy = "occurred_at"


@admin.register(StockReservation)
class StockReservationAdmin(ReadOnlyAdmin):
    list_display = ["id", "order_item", "lot", "qty", "status"]
    list_filter = ["status"]
    search_fields = ["order_item__order__order_no", "lot__product__sku"]



@admin.register(PartStockLot)
class PartStockLotAdmin(ReadOnlyAdmin):
    # parts stock changes only through inventory/services.py
    list_display = ["id", "part", "batch", "on_hand", "unit_cost", "created_at"]
    search_fields = ["part__name", "part__product__sku", "batch__batch_no"]


@admin.register(PartStockMovement)
class PartStockMovementAdmin(ReadOnlyAdmin):
    list_display = ["occurred_at", "lot", "movement_type", "qty", "batch", "actor", "reason"]
    list_filter = ["movement_type"]
