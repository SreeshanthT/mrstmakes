from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import LithophaneQuote


@admin.register(LithophaneQuote)
class LithophaneQuoteAdmin(ReadOnlyAdmin):
    # quotes change only through the store's services; staff only look
    list_display = ["token", "size", "status", "est_price", "final_price", "expires_at", "created_at"]
    list_filter = ["status"]
    search_fields = ["token"]
    exclude = ["photo_key", "preview_key", "stl_key", "sliced_3mf_key"]  # storage keys are never shown
