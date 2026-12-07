from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import (
    LithophaneQuote, StoreAccount, StoreAddress, StoreCartLine, StoreLoginCode, StoreSession, StoreShowcase,
    StoreWishlistItem,
)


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


# customer accounts (#337): looked at only; their secrets (password hash, code and session hashes) are never shown

@admin.register(StoreAccount)
class StoreAccountAdmin(ReadOnlyAdmin):
    list_display = ["email", "name", "phone", "active", "verified_at", "last_login_at"]
    search_fields = ["email", "name", "phone"]
    exclude = ["password"]


@admin.register(StoreAddress)
class StoreAddressAdmin(ReadOnlyAdmin):
    list_display = ["account", "name", "city", "pincode", "is_default"]
    search_fields = ["account__email", "name"]


@admin.register(StoreLoginCode)
class StoreLoginCodeAdmin(ReadOnlyAdmin):
    list_display = ["email", "created_at", "expires_at", "tries", "used_at"]
    exclude = ["code_hash"]


@admin.register(StoreSession)
class StoreSessionAdmin(ReadOnlyAdmin):
    list_display = ["account", "method", "created_at", "expires_at"]
    exclude = ["key_hash"]


@admin.register(StoreCartLine)
class StoreCartLineAdmin(ReadOnlyAdmin):
    # the customer's own; a quote token is their secret, so it is not shown
    list_display = ["account", "product", "qty", "seen_price", "created_at"]
    exclude = ["quote_token"]


@admin.register(StoreWishlistItem)
class StoreWishlistItemAdmin(ReadOnlyAdmin):
    list_display = ["account", "product", "honeycomb_design", "created_at"]
