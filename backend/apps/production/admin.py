from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import BatchSpoolUsage, PrintBatch


class SpoolUsageInline(admin.TabularInline):
    model = BatchSpoolUsage
    extra = 0
    can_delete = False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(PrintBatch)
class PrintBatchAdmin(ReadOnlyAdmin):
    list_display = ["batch_no", "printer", "product", "status", "qty_planned", "qty_good", "qty_rejected", "started_at"]
    list_filter = ["status", "printer"]
    search_fields = ["batch_no", "product__sku"]
    inlines = [SpoolUsageInline]


@admin.register(BatchSpoolUsage)
class BatchSpoolUsageAdmin(ReadOnlyAdmin):
    list_display = ["batch", "spool", "grams_used"]
    search_fields = ["batch__batch_no"]
