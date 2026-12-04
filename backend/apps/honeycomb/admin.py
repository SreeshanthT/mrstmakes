from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import FrameSize, HoneycombQuote, HoneycombUnit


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
