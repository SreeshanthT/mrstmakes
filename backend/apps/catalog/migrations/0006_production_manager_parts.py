"""The Production Manager creates products and sets their parts (P1.8, docs/03). These are added to an
existing Production Manager group; whatever else the Owner gave or took from the group is kept, and the
change is audited. Going back removes these five again, also if the Owner had given them by hand."""
from django.contrib.auth.management import create_permissions
from django.db import migrations

ADDED = (
    "catalog.add_product", "catalog.change_product",
    "catalog.view_productpart", "catalog.add_productpart", "catalog.change_productpart",
)


def _perms(apps):
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None
    Permission = apps.get_model("auth", "Permission")
    found = []
    for perm in ADDED:
        app_label, codename = perm.split(".", 1)
        found.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
    return found


def forwards(apps, schema_editor):
    group = apps.get_model("auth", "Group").objects.filter(name="Production Manager").first()
    if group is None:
        return
    wanted = _perms(apps)
    before = set(group.permissions.values_list("pk", flat=True))
    group.permissions.add(*wanted)
    if not {p.pk for p in wanted} <= before:
        apps.get_model("core", "AuditLog").objects.create(
            actor=None, action="update", table_name="auth_group", row_id=str(group.pk),
            before_json={"permission_count": len(before)},
            after_json={"permission_count": group.permissions.count(), "via": "migration catalog.0006"},
        )


def backwards(apps, schema_editor):
    group = apps.get_model("auth", "Group").objects.filter(name="Production Manager").first()
    if group is not None:
        group.permissions.remove(*_perms(apps))


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0004_default_roles"),
        ("catalog", "0005_product_parts"),
    ]

    operations = [migrations.RunPython(forwards, backwards)]
