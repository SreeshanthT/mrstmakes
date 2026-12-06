"""The ready-made designs priced at an all-black ("honeycomb") frame before #336 hold the desk stand in their prices
and parts (no keyholes): they are taken off sale until priced again (docs/honeycomb.md "Desk stand")."""
from django.db import migrations


def off_sale(apps, schema_editor):
    HoneycombDesign = apps.get_model("honeycomb", "HoneycombDesign")
    ids = (apps.get_model("honeycomb", "HoneycombDesignPrice").objects
           .filter(frame__style="honeycomb").values_list("design_id", flat=True))
    HoneycombDesign.objects.filter(pk__in=list(ids), published=True).update(published=False, featured=False)


class Migration(migrations.Migration):

    dependencies = [
        ("honeycomb", "0016_stand_products"),
    ]

    operations = [
        migrations.RunPython(off_sale, migrations.RunPython.noop),
    ]
