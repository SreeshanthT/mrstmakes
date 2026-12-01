"""The own store's channel (#173): kind store, commission = Razorpay's standard fee, editable in Channels."""
from decimal import Decimal

from django.db import migrations


def add_website(apps, schema_editor):
    Channel = apps.get_model("sales", "Channel")
    Channel.objects.get_or_create(code="website", defaults={"kind": "store", "commission_pct": Decimal("2.00")})


def remove_website(apps, schema_editor):
    Channel = apps.get_model("sales", "Channel")
    # only when nothing was sold through it
    Channel.objects.filter(code="website", orders__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("sales", "0006_order_payment_fields")]

    operations = [migrations.RunPython(add_website, remove_website)]
