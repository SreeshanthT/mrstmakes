"""Staff roles are Django groups holding Django permissions (docs/03).

DEFAULT_ROLES is each role's starting set. The Owner can change a group, or make a new one, in
Django admin without a code change; `manage.py create_roles --reset` puts these defaults back.
"""
from django.db import transaction

OWNER = "Owner"
PRODUCTION = "Production Manager"
PACKING = "Packing"
SUPPORT = "Support"
ROLES = (OWNER, PRODUCTION, PACKING, SUPPORT)
ALL = "__all__"  # every permission there is

DEFAULT_ROLES = {
    OWNER: ALL,
    PRODUCTION: (
        "catalog.view_product", "catalog.add_product", "catalog.change_product",
        "catalog.view_productpart", "catalog.add_productpart", "catalog.change_productpart",
        "catalog.view_lithophanesize", "catalog.view_component",
        "catalog.view_printer",
        "catalog.view_filamentspool", "catalog.add_filamentspool", "catalog.change_filamentspool",
        "production.view_printbatch", "production.add_printbatch", "production.run_printbatch",
        "production.qc_printbatch",
        "inventory.view_stocklot", "inventory.view_partstocklot",
        "fulfilment.view_lithophaneunit", "fulfilment.reject_lithophane",
        "production.view_slicerprofile", "production.add_slicerprofile", "production.change_slicerprofile",
        "honeycomb.view_framesize", "honeycomb.add_framesize", "honeycomb.change_framesize",
        "honeycomb.view_honeycombunit", "honeycomb.change_honeycombunit",
        "honeycomb.view_honeycombdesign", "honeycomb.add_honeycombdesign", "honeycomb.change_honeycombdesign",
    ),
    PACKING: (
        "catalog.view_product", "sales.view_salesorder", "sales.ship_salesorder",
        "fulfilment.view_shipment", "fulfilment.mark_return_shipment", "fulfilment.restock_shipment",
        "inventory.view_stocklot", "honeycomb.view_framesize", "honeycomb.view_honeycombunit",
    ),
    SUPPORT: (
        "catalog.view_product", "sales.view_channel", "sales.view_salesorder", "sales.add_salesorder",
        "sales.confirm_salesorder", "sales.cancel_salesorder", "sales.view_customer", "sales.add_customer", "sales.change_customer",
        "sales.record_payment_salesorder",
        "fulfilment.view_shipment", "fulfilment.mark_return_shipment",
        "fulfilment.view_lithophaneunit", "fulfilment.upload_lithophane", "fulfilment.approve_lithophane",
        "inventory.view_stocklot",
    ),
}


def role_of(user) -> str | None:
    """The role name to show: "Owner" for a superuser, else the user's group (a default role first).
    Display only: access is decided by permissions, never by this name. Uses prefetched groups."""
    if user.is_superuser:
        return OWNER
    names = sorted(g.name for g in user.groups.all())
    for role in ROLES:
        if role in names:
            return role
    return names[0] if names else None


def _permissions(Permission, names):
    if names == ALL:
        return list(Permission.objects.all())
    wanted = {tuple(n.split(".", 1)) for n in names}
    found = [p for p in Permission.objects.select_related("content_type")
             .filter(codename__in={c for _, c in wanted})
             if (p.content_type.app_label, p.codename) in wanted]
    missing = wanted - {(p.content_type.app_label, p.codename) for p in found}
    if missing:
        raise LookupError(f"Unknown permissions: {sorted('.'.join(m) for m in missing)}")
    return found


def sync_roles(*, reset=False, Group=None, Permission=None, audit_log=None) -> dict:
    """Create the default groups. A new group gets its default set; with reset=True an existing group
    is put back to exactly its default set. Otherwise existing groups are left as the Owner set them,
    except the Owner group, which is always topped up to every permission.
    Returns {group name: "created" | "reset" | "kept"}. Group/Permission can be historical models.
    With audit_log (apps.core.audit.log), every group whose set changed gets an audit row."""
    if Group is None:
        from django.contrib.auth.models import Group
    if Permission is None:
        from django.contrib.auth.models import Permission
    result = {}
    with transaction.atomic():
        for name, perms in DEFAULT_ROLES.items():
            group, created = Group.objects.get_or_create(name=name)
            if created or reset or perms == ALL:  # the Owner always has every permission
                wanted = _permissions(Permission, perms)
                before = set(group.permissions.values_list("pk", flat=True))
                group.permissions.set(wanted)
                if audit_log is not None and before != {p.pk for p in wanted}:
                    audit_log(None, "update", "auth_group", group.pk, {"permission_count": len(before)},
                              {"permission_count": len(wanted),
                               "via": "create_roles --reset" if reset else "create_roles"})
            result[name] = "created" if created else ("reset" if reset else "kept")
    return result
