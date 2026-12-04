"""#238: the Production Manager edits slicer profiles (docs/03). Added to an existing Production Manager group,
keeping whatever else the Owner gave or took, and audited."""
from django.contrib.auth.management import create_permissions
from django.db import migrations

ADDED = ("production.view_slicerprofile", "production.add_slicerprofile", "production.change_slicerprofile")
GROUP = "Production Manager"


def _perms(apps):
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None
    Permission = apps.get_model("auth", "Permission")
    return [Permission.objects.get(content_type__app_label=p.split(".")[0], codename=p.split(".")[1]) for p in ADDED]


def grant(apps, schema_editor):
    group = apps.get_model("auth", "Group").objects.filter(name=GROUP).first()
    if group is None:
        return
    wanted = _perms(apps)
    before = set(group.permissions.values_list("pk", flat=True))
    group.permissions.add(*wanted)
    if not {p.pk for p in wanted} <= before:
        apps.get_model("core", "AuditLog").objects.create(
            actor=None, action="update", table_name="auth_group", row_id=str(group.pk),
            before_json={"permission_count": len(before)},
            after_json={"permission_count": group.permissions.count(), "via": "migration production.0016"},
        )


def revoke(apps, schema_editor):
    group = apps.get_model("auth", "Group").objects.filter(name=GROUP).first()
    if group is not None:
        group.permissions.remove(*_perms(apps))


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0004_default_roles"),
        ("production", "0015_slicer_profile_import"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
