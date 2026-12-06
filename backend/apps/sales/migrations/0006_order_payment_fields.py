"""Online payment fields on orders (#173). public_token is added in three steps so every existing order
gets its own UUID: nullable, filled one per row, then unique and required."""
import uuid

import django.db.models.deletion
from django.db import migrations, models


def fill_tokens(apps, schema_editor):
    SalesOrder = apps.get_model("sales", "SalesOrder")
    for order in SalesOrder.objects.filter(public_token__isnull=True).only("pk"):
        SalesOrder.objects.filter(pk=order.pk).update(public_token=uuid.uuid4())


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0005_support_view_channel'),
        ('store', '0003_quote_is_test'),
    ]

    operations = [
        migrations.AddField(
            model_name='orderitem',
            name='store_quote',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='order_items', to='store.lithophanequote'),
        ),
        migrations.AddField(
            model_name='salesorder',
            name='paid_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='salesorder',
            name='payment_id',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='salesorder',
            name='payment_ref',
            field=models.CharField(blank=True, max_length=64),
        ),
        migrations.AddField(
            model_name='salesorder',
            name='public_token',
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.RunPython(fill_tokens, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='salesorder',
            name='public_token',
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
        migrations.AddConstraint(
            model_name='salesorder',
            constraint=models.UniqueConstraint(condition=models.Q(('payment_ref', ''), _negated=True), fields=('payment_ref',), name='order_payment_ref_unique'),
        ),
    ]
