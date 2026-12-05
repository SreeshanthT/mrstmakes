from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import LithophaneQuote, StoreShowcase


@admin.register(LithophaneQuote)
class LithophaneQuoteAdmin(ReadOnlyAdmin):
    # quotes change only through the store's services; staff only look
    list_display = ["token", "size", "status", "est_price", "final_price", "expires_at", "created_at"]
    list_filter = ["status"]
    search_fields = ["token"]
    exclude = ["photo_key", "preview_key", "stl_key", "sliced_3mf_key"]  # storage keys are never shown


@admin.register(StoreShowcase)
class StoreShowcaseAdmin(ReadOnlyAdmin):
    # kept in the admin panel (rules and audit in services), so read-only here
    list_display = ["title", "badge", "link", "sort", "active"]
    exclude = ["image_key", "image_pending_key"]
