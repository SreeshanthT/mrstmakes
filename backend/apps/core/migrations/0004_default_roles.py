"""Roles become groups holding Django permissions (docs/03). The old "Production" group is renamed
"Production Manager" (its members keep their access), and every default group gets its default set."""
from django.contrib.auth.management import create_permissions
from django.db import migrations


def forwards(apps, schema_editor):
    from apps.core.roles import PRODUCTION, sync_roles

    # Django adds permissions after all migrations; the defaults below need them now (fresh database)
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    Group = apps.get_model("auth", "Group")
    old = Group.objects.filter(name="Production").first()
    if old is not None and not Group.objects.filter(name=PRODUCTION).exists():
        old.name = PRODUCTION
        old.save(update_fields=["name"])
    sync_roles(reset=True, Group=Group, Permission=apps.get_model("auth", "Permission"))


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

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
