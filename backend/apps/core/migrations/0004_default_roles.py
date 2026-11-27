"""Roles become groups holding Django permissions (docs/03). The old "Production" group is renamed
"Production Manager" (its members keep their access), and every default group gets its default set.

The sets are frozen here as they were when this migration was written, so later changes to
apps/core/roles.py cannot break a fresh migrate (`create_roles --reset` applies the current ones).
"""
from django.contrib.auth.management import create_permissions
from django.db import migrations

ROLES_AT_0004 = {
    "Production Manager": (
        "catalog.view_product", "catalog.view_printer",
        "catalog.view_filamentspool", "catalog.add_filamentspool", "catalog.change_filamentspool",
        "production.view_printbatch", "production.add_printbatch", "production.run_printbatch",
        "production.qc_printbatch", "inventory.view_stocklot",
        "fulfilment.view_lithophaneunit", "fulfilment.reject_lithophane",
    ),
    "Packing": (
        "catalog.view_product", "sales.view_salesorder", "sales.ship_salesorder",
        "fulfilment.view_shipment", "fulfilment.mark_return_shipment", "fulfilment.restock_shipment",
        "inventory.view_stocklot",
    ),
    "Support": (
        "catalog.view_product", "sales.view_salesorder", "sales.add_salesorder", "sales.confirm_salesorder",
        "sales.cancel_salesorder", "sales.view_customer", "sales.add_customer", "sales.change_customer",
        "fulfilment.view_shipment", "fulfilment.mark_return_shipment",
        "fulfilment.view_lithophaneunit", "fulfilment.upload_lithophane", "fulfilment.approve_lithophane",
        "inventory.view_stocklot",
    ),
}


def forwards(apps, schema_editor):
    # Django adds permissions after all migrations; the sets below need them now (fresh database)
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Group = apps.get_model("auth", "Group")
    Permission = apps.get_model("auth", "Permission")
    old = Group.objects.filter(name="Production").first()
    if old is not None and not Group.objects.filter(name="Production Manager").exists():
        old.name = "Production Manager"
        old.save(update_fields=["name"])

    owner, _ = Group.objects.get_or_create(name="Owner")
    owner.permissions.set(Permission.objects.all())  # topped up again after every migrate (core/apps.py)
    for name, perms in ROLES_AT_0004.items():
        group, _ = Group.objects.get_or_create(name=name)
        found = []
        for perm in perms:
            app_label, codename = perm.split(".", 1)
            found.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
        group.permissions.set(found)


def backwards(apps, schema_editor):
    # the code before this migration checks group names, so give the Production group its name back
    Group = apps.get_model("auth", "Group")
    if not Group.objects.filter(name="Production").exists():
        Group.objects.filter(name="Production Manager").update(name="Production")


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0003_permissions"),
        ("catalog", "0003_printer_wear"),
        ("production", "0003_permissions"),
        ("inventory", "0002_permissions"),
        ("sales", "0004_permissions"),
        ("fulfilment", "0002_permissions"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
