from django.contrib import admin

from apps.core.admin_base import AuditedAdmin, ReadOnlyAdmin

from .models import (BomLine, Component, DesignSlice, FilamentSpool, LithophaneSize, PartAlias, Printer, Product,
                     ProductImage, ProductPart)


@admin.register(Product)
class ProductAdmin(AuditedAdmin):
    list_display = ["sku", "name", "category", "tracking_level", "base_price", "reorder_level", "active"]
    list_filter = ["category", "tracking_level", "active"]
    search_fields = ["sku", "name"]
    # designs are set up in the panel, where the publishing rules (artwork, a ready slice) are checked
    # the print figures come from the sliced file, and specs and profiles are checked in the panel (#335)
    readonly_fields = ["deleted_at", "is_design", "store_published", "store_featured", "store_sort", "weight_g",
                       "print_minutes", "plate_grams", "plate_minutes", "specs", "process_profile",
                       "filament_profile", "units_per_plate"]
    # storage keys are never shown or typed in; files go through core/storage
    exclude = ["stl_key", "design_image_key", "design_image_pending_key", "sliced_3mf_key", "stl_pending_key",
               "sliced_pending_key"]


@admin.register(Printer)
class PrinterAdmin(AuditedAdmin):
    list_display = ["code", "name", "model", "status", "life_hours", "active"]
    list_filter = ["status", "active"]
    search_fields = ["code", "name", "serial_no"]
    # free / busy changes only through batches; the LAN connection is set in the panel, where the
    # access code is encrypted, and the encrypted code is never shown
    readonly_fields = ["status", "connection", "host"]
    exclude = ["access_code_enc"]


@admin.register(FilamentSpool)
class FilamentSpoolAdmin(AuditedAdmin):
    list_display = ["id", "material", "colour", "brand", "grams_left", "cost_per_kg"]
    list_filter = ["material", "colour"]
    search_fields = ["material", "colour", "brand"]

    def get_readonly_fields(self, request, obj=None):
        # grams left is only reduced by batch usage
        return ["grams_left"] if obj else []

    def get_exclude(self, request, obj=None):
        return ["grams_left"] if obj is None else []  # a new spool starts full (set from grams_initial)

    def save_model(self, request, obj, form, change):
        if not change:
            obj.grams_left = obj.grams_initial
        super().save_model(request, obj, form, change)



# parts and aliases are set in the panel, where the services check their rules (docs/04)
@admin.register(ProductPart)
class ProductPartAdmin(ReadOnlyAdmin):
    list_display = ["product", "name", "qty_per_product", "weight_g", "active"]
    list_filter = ["active"]
    search_fields = ["product__sku", "name"]


@admin.register(PartAlias)
class PartAliasAdmin(ReadOnlyAdmin):
    list_display = ["alias", "part", "product"]
    search_fields = ["alias", "part__name", "product__sku"]


@admin.register(LithophaneSize)
class LithophaneSizeAdmin(AuditedAdmin):
    # the model's clean() refuses a product that is not a unit-tracked lithophane, as the panel does
    list_display = ["name", "width_mm", "height_mm", "orientation", "addon_name", "product", "active",
                    "sort_order"]
    list_filter = ["active", "orientation"]
    search_fields = ["name"]
    readonly_fields = ["orientation"]


@admin.register(DesignSlice)
class DesignSliceAdmin(ReadOnlyAdmin):
    list_display = ["product", "size", "status", "suggested_price", "price_override", "updated_at"]
    list_filter = ["status"]
    search_fields = ["product__sku", "size__name"]
    exclude = ["sliced_3mf_key"]


@admin.register(Component)
class ComponentAdmin(AuditedAdmin):
    list_display = ["name", "unit", "unit_cost", "active"]
    list_filter = ["unit", "active"]
    search_fields = ["name"]


@admin.register(ProductImage)
class ProductImageAdmin(ReadOnlyAdmin):
    """Photos are added in the panel (two-step upload), where the file checks and the audit apply."""

    exclude = ["key"]  # storage keys are never shown
    list_display = ["product", "sort_order", "alt", "ready"]
    search_fields = ["product__sku", "product__name"]


@admin.register(BomLine)
class BomLineAdmin(ReadOnlyAdmin):
    """Bills of materials are edited in the panel (sizes and frames), where the rules and the audit apply."""

    list_display = ["lithophane_size", "frame_size", "kind", "component", "name", "qty", "grams", "minutes",
                    "sort_order"]
    search_fields = ["component__name", "name", "lithophane_size__name", "frame_size__name"]
