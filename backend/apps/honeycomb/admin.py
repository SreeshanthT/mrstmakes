from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import FrameSize, HoneycombDesign, HoneycombDesignPrice, HoneycombQuote, HoneycombUnit


@admin.register(FrameSize)
class FrameSizeAdmin(ReadOnlyAdmin):
    # managed in the admin panel (rules and audit in services), so read-only here
    list_display = ["name", "shape", "art_width_mm", "art_height_mm", "frame_width_mm", "active", "sort_order"]
    list_filter = ["shape", "active"]


@admin.register(HoneycombQuote)
class HoneycombQuoteAdmin(ReadOnlyAdmin):
    # storage keys are never shown: they point at customers' photos
    list_display = ["token", "status", "frame", "est_price", "final_price", "created_at", "expires_at"]
    list_filter = ["status"]
    exclude = ["photo_key", "prepared_key", "client_preview_key", "stl_zip_key", "sliced_keys"]


@admin.register(HoneycombUnit)
class HoneycombUnitAdmin(ReadOnlyAdmin):
    list_display = ["unit_code", "status", "order_item", "legacy_number", "created_at"]
    list_filter = ["status"]
    exclude = ["photo_key", "prepared_key", "client_preview_key", "final_preview_key", "stl_zip_key", "sliced_keys"]


@admin.register(HoneycombDesign)
class HoneycombDesignAdmin(ReadOnlyAdmin):
    # set up in the admin panel (preparing, pricing and the store rules live in services), so read-only here
    list_display = ["name", "status", "orient", "published", "featured", "sort", "active"]
    list_filter = ["status", "published", "active"]
    exclude = ["art_key", "art_pending_key", "prepared_key"]


@admin.register(HoneycombDesignPrice)
class HoneycombDesignPriceAdmin(ReadOnlyAdmin):
    list_display = ["design", "frame", "price_override", "quote"]
