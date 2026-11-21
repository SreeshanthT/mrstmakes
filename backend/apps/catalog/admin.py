from django.contrib import admin

from apps.core.admin_base import AuditedAdmin

from .models import FilamentSpool, Printer, Product


@admin.register(Product)
class ProductAdmin(AuditedAdmin):
    list_display = ["sku", "name", "category", "tracking_level", "base_price", "reorder_level", "active"]
    list_filter = ["category", "tracking_level", "active"]
    search_fields = ["sku", "name"]
    readonly_fields = ["deleted_at"]


@admin.register(Printer)
class PrinterAdmin(AuditedAdmin):
    list_display = ["code", "name", "model", "status", "active"]
    list_filter = ["status", "active"]
    search_fields = ["code", "name", "serial_no"]
    readonly_fields = ["status"]  # free / busy changes only through batches


@admin.register(FilamentSpool)
class FilamentSpoolAdmin(AuditedAdmin):
    list_display = ["id", "material", "colour", "brand", "grams_left", "cost_per_kg"]
    list_filter = ["material", "colour"]
    search_fields = ["material", "colour", "brand"]

    def get_readonly_fields(self, request, obj=None):
        # grams left is only reduced by batch usage; on a new spool it is set from grams_initial
        return ["grams_left"] if obj else []

    def save_model(self, request, obj, form, change):
        if not change:
            obj.grams_left = obj.grams_initial
        super().save_model(request, obj, form, change)
