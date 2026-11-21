from django.contrib import admin

from apps.core.admin_base import AuditedAdmin, ReadOnlyAdmin

from .models import Channel, ChannelListing, Customer, OrderItem, SalesOrder


@admin.register(Channel)
class ChannelAdmin(AuditedAdmin):
    list_display = ["code", "kind", "commission_pct", "active"]
    list_filter = ["kind", "active"]
    search_fields = ["code"]

    def get_readonly_fields(self, request, obj=None):
        return ["code", "kind"] if obj else []  # webhooks and imports find a channel by code


@admin.register(Customer)
class CustomerAdmin(AuditedAdmin):
    list_display = ["name", "phone", "email", "source_channel", "active"]
    list_filter = ["active", "source_channel"]
    search_fields = ["name", "phone", "email"]


@admin.register(ChannelListing)
class ChannelListingAdmin(ReadOnlyAdmin):
    # prices and pushed figures change through /listings/ (validated and audited)
    list_display = ["product", "channel", "external_id", "price", "qty_pushed", "last_synced_at"]
    list_filter = ["channel"]
    search_fields = ["product__sku", "external_id"]


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(SalesOrder)
class SalesOrderAdmin(ReadOnlyAdmin):
    # statuses change only through the order actions (confirm, cancel, ship ...)
    list_display = ["order_no", "channel", "channel_order_ref", "customer", "status", "total", "placed_at"]
    list_filter = ["status", "channel", "payment_status"]
    search_fields = ["order_no", "channel_order_ref", "customer__name"]
    date_hierarchy = "placed_at"
    inlines = [OrderItemInline]


@admin.register(OrderItem)
class OrderItemAdmin(ReadOnlyAdmin):
    list_display = ["order", "product", "qty", "unit_price", "unit_cost"]
    search_fields = ["order__order_no", "product__sku"]
