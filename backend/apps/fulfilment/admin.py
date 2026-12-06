from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import LithophaneUnit, Shipment, ShipmentEvent


class ShipmentEventInline(admin.TabularInline):
    model = ShipmentEvent
    extra = 0
    can_delete = False
    exclude = ["raw_json"]

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Shipment)
class ShipmentAdmin(ReadOnlyAdmin):
    list_display = ["awb", "order", "carrier", "status", "shipped_at", "delivered_at"]
    list_filter = ["status", "carrier"]
    search_fields = ["awb", "order__order_no"]
    exclude = ["label_key"]  # the label is fetched through a short-lived link, never by key
    inlines = [ShipmentEventInline]


@admin.register(ShipmentEvent)
class ShipmentEventAdmin(ReadOnlyAdmin):
    list_display = ["occurred_at", "shipment", "status", "location"]
    search_fields = ["shipment__awb"]
    exclude = ["raw_json"]


@admin.register(LithophaneUnit)
class LithophaneUnitAdmin(ReadOnlyAdmin):
    # customer photos are personal data: keys are hidden; statuses change only through the API
    list_display = ["unit_code", "order_item", "status", "size", "approved_at", "batch", "photo_deleted_at"]
    list_filter = ["status"]
    search_fields = ["unit_code", "order_item__order__order_no"]
    exclude = ["photo_key", "preview_key"]
