"""Django admin for roles and users: the Owner edits a role's permissions, or a user's roles, here.
Each change to those lists writes an audit row (docs/03 "Roles are permissions")."""
from django.contrib import admin
from django.contrib.auth.admin import GroupAdmin, UserAdmin
from django.contrib.auth.models import Group, User

from . import audit


def _names(perms) -> list[str]:
    return sorted(f"{p.content_type.app_label}.{p.codename}" for p in perms)


class _AuditListChange:
    """save_related() saves the m2m lists; log what was added and removed."""

    audit_field = ""  # the m2m field to watch
    audit_table = ""

    def _snapshot(self, obj):
        rel = getattr(obj, self.audit_field)
        if self.audit_field in ("permissions", "user_permissions"):
            return _names(rel.select_related("content_type"))
        return sorted(rel.values_list("name", flat=True))

    def save_related(self, request, form, formsets, change):
        obj = form.instance
        before = self._snapshot(obj) if change else []
        super().save_related(request, form, formsets, change)
        after = self._snapshot(obj)
        if before != after:
            audit.log(request.user, "update", self.audit_table, obj.pk,
                      {self.audit_field: before},
                      {self.audit_field: after, "added": sorted(set(after) - set(before)),
                       "removed": sorted(set(before) - set(after)), "via": "admin"})


class AuditedGroupAdmin(_AuditListChange, GroupAdmin):
    audit_field = "permissions"
    audit_table = "auth_group"


class AuditedUserAdmin(_AuditListChange, UserAdmin):
    audit_field = "groups"
    audit_table = "auth_user"

    def save_related(self, request, form, formsets, change):
        perms_before = _names(form.instance.user_permissions.select_related("content_type")) if change else []
        super().save_related(request, form, formsets, change)
        perms_after = _names(form.instance.user_permissions.select_related("content_type"))
        if perms_before != perms_after:
            audit.log(request.user, "update", "auth_user", form.instance.pk, {"user_permissions": perms_before},
                      {"user_permissions": perms_after, "via": "admin"})


def _superusers_only(request):
    # the back office is for superusers (docs/03): an is_staff login, even one in the Owner group, cannot
    # open it, so nobody can make themselves a superuser through a role
    return request.user.is_active and request.user.is_superuser


admin.site.has_permission = _superusers_only

admin.site.unregister(Group)
admin.site.register(Group, AuditedGroupAdmin)
admin.site.unregister(User)
admin.site.register(User, AuditedUserAdmin)
