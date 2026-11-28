from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import (
    BatchSpoolUsage, Bridge, PrintBatch, PrinterAssignment, PrinterLiveStatus, PrintRun, PrintRunLine,
    PrintRunSpoolUsage,
)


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


@admin.register(Bridge)
class BridgeAdmin(ReadOnlyAdmin):
    # tokens are made with `manage.py create_bridge`; only their hash is stored, and it is not shown
    list_display = ["name", "active", "last_seen_at", "created_at"]
    exclude = ["token_hash"]


@admin.register(PrinterLiveStatus)
class PrinterLiveStatusAdmin(ReadOnlyAdmin):
    list_display = ["printer", "state", "progress_pct", "job_name", "reported_at", "received_at"]
    list_filter = ["state"]


# runs and assignments change only through the production services (docs/04)
@admin.register(PrinterAssignment)
class PrinterAssignmentAdmin(ReadOnlyAdmin):
    list_display = ["printer", "batch", "assigned_at", "assigned_by"]


@admin.register(PrintRun)
class PrintRunAdmin(ReadOnlyAdmin):
    list_display = ["id", "batch", "printer", "status", "outcome", "started_at", "ended_at", "finished_by"]
    list_filter = ["status", "outcome", "printer"]
    search_fields = ["batch__batch_no", "job_name"]
    list_select_related = ["batch", "printer"]


@admin.register(PrintRunLine)
class PrintRunLineAdmin(ReadOnlyAdmin):
    list_display = ["run", "part", "object_name", "qty_printed", "qty_skipped", "qty_good", "qty_rejected"]
    search_fields = ["run__batch__batch_no", "object_name"]
    list_select_related = ["run__batch", "run__printer", "part__product"]


@admin.register(PrintRunSpoolUsage)
class PrintRunSpoolUsageAdmin(ReadOnlyAdmin):
    list_display = ["run", "spool", "grams_used"]
