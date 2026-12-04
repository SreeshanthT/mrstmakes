from django.contrib import admin

from apps.core.admin_base import ReadOnlyAdmin

from .models import (
    Bridge, PrintBatch, PrinterAssignment, PrinterLiveStatus, PrintRun, PrintRunLine,
    PrintRunSpoolUsage, SlicerProfile, SlicerProfileImport, SlicerProfileVersion,
)


@admin.register(PrintBatch)
class PrintBatchAdmin(ReadOnlyAdmin):
    list_display = ["batch_no", "product", "status", "qty_planned", "qty_good", "qty_rejected", "started_at"]
    list_filter = ["status"]
    search_fields = ["batch_no", "product__sku"]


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


@admin.register(SlicerProfile)
class SlicerProfileAdmin(ReadOnlyAdmin):
    # edited in the admin panel (versions are never changed), so read-only here
    list_display = ["name", "kind", "base_preset", "active", "current"]
    list_filter = ["kind", "active"]


@admin.register(SlicerProfileVersion)
class SlicerProfileVersionAdmin(ReadOnlyAdmin):
    list_display = ["profile", "number", "note", "created_by", "created_at"]
    list_filter = ["profile"]


@admin.register(SlicerProfileImport)
class SlicerProfileImportAdmin(ReadOnlyAdmin):
    list_display = ["name", "kind", "status", "profile", "created_by", "created_at"]
    list_filter = ["status", "kind"]
    exclude = ["preset"]
