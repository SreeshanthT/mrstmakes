"""Django admin bases. The admin is a back office only: it never bypasses the services.

- ReadOnlyAdmin: view only (stock, batches, orders, shipments, logs ...). Stock changes only through
  inventory/services.py and statuses only through the API actions, so admin cannot add, change or delete.
- AuditedAdmin: add and change for master data (catalog, channels, customers); every save writes an
  audit row with the changed fields, and nothing is deleted (rows are deactivated instead).
"""
from django.contrib import admin
from django.forms.models import model_to_dict

from . import audit


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class AuditedAdmin(admin.ModelAdmin):
    actions = None  # no bulk delete

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        fields = list(form.changed_data) if change else [f.name for f in obj._meta.concrete_fields if f.editable]
        before = {}
        if change and fields:
            before = {k: str(v) for k, v in model_to_dict(type(obj).objects.get(pk=obj.pk), fields=fields).items()}
        super().save_model(request, obj, form, change)
        if change and not fields:
            return
        after = {k: str(v) for k, v in model_to_dict(obj, fields=fields).items()}
        audit.log(request.user, "update" if change else "create",
                  f"{obj._meta.app_label}_{obj._meta.model_name}", obj.pk, before, {**after, "via": "admin"})
