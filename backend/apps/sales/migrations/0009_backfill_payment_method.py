"""#234: website orders placed so far were all placed for Razorpay; the paid ones were paid there. Support may
record payments taken outside the app (docs/03): added to an existing Support group, keeping whatever else the
Owner gave or took, and audited."""
from django.contrib.auth.management import create_permissions
from django.db import migrations

ADDED = ("sales.record_payment_salesorder",)


def backfill(apps, schema_editor):
    SalesOrder = apps.get_model("sales", "SalesOrder")
    website = SalesOrder.objects.filter(channel__code="website")
    website.filter(payment_mode="").update(payment_mode="razorpay")
    website.filter(payment_method="").exclude(payment_id="").filter(payment_status__in=["paid", "refunded"]).update(
        payment_method="razorpay")


def _perms(apps):
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None
    Permission = apps.get_model("auth", "Permission")
    return [Permission.objects.get(content_type__app_label=p.split(".")[0], codename=p.split(".")[1]) for p in ADDED]


def grant_support(apps, schema_editor):
    group = apps.get_model("auth", "Group").objects.filter(name="Support").first()
    if group is None:
        return
    wanted = _perms(apps)
    before = set(group.permissions.values_list("pk", flat=True))
    group.permissions.add(*wanted)
    if not {p.pk for p in wanted} <= before:
        apps.get_model("core", "AuditLog").objects.create(
            actor=None, action="update", table_name="auth_group", row_id=str(group.pk),
            before_json={"permission_count": len(before)},
            after_json={"permission_count": group.permissions.count(), "via": "migration sales.0009"},
        )


def revoke_support(apps, schema_editor):
    group = apps.get_model("auth", "Group").objects.filter(name="Support").first()
    if group is not None:
        group.permissions.remove(*_perms(apps))


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("core", "0004_default_roles"),
        ("sales", "0008_order_payment_method"),
    ]

    operations = [
        migrations.RunPython(backfill, migrations.RunPython.noop),
        migrations.RunPython(grant_support, revoke_support),
    ]
