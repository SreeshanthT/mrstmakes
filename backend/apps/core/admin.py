from django.contrib import admin

from . import admin_auth  # noqa: F401  (audited Group and User admin)
from .admin_base import ReadOnlyAdmin
from .models import AuditLog, ElectricityTariff, IdempotencyKey, Setting, SyncEvent, TariffSlot


@admin.register(Setting)
class SettingAdmin(ReadOnlyAdmin):
    # changed through PATCH /settings/, which validates each value and audits it
    list_display = ["key", "value", "updated_by", "updated_at"]
    search_fields = ["key"]


@admin.register(AuditLog)
class AuditLogAdmin(ReadOnlyAdmin):
    list_display = ["occurred_at", "actor", "action", "table_name", "row_id"]
    list_filter = ["action", "table_name"]
    search_fields = ["table_name", "row_id", "actor__username"]
    date_hierarchy = "occurred_at"


@admin.register(SyncEvent)
class SyncEventAdmin(ReadOnlyAdmin):
    list_display = ["received_at", "source", "external_id", "status"]
    list_filter = ["source", "status"]
    search_fields = ["external_id"]
    exclude = ["payload_json"]  # raw inbound messages can hold customer names, phones and addresses


@admin.register(IdempotencyKey)
class IdempotencyKeyAdmin(ReadOnlyAdmin):
    list_display = ["created_at", "user", "method", "path", "response_status"]
    search_fields = ["key", "path"]
    exclude = ["response_body", "request_hash"]



# tariffs are added in the Settings screen, where the 24-hour cover is checked and the change audited
@admin.register(ElectricityTariff)
class ElectricityTariffAdmin(ReadOnlyAdmin):
    list_display = ["effective_from", "note"]


@admin.register(TariffSlot)
class TariffSlotAdmin(ReadOnlyAdmin):
    list_display = ["tariff", "start_time", "end_time", "rate_per_kwh"]
