"""The all-black honeycomb became a desk piece with a stand and no keyholes (#326). Quotes and units that exist
already were priced and sold as wall art: mark their settings "mount": "wall", so a rebuild keeps their keyholes
and adds no stand (engine.build_parts). Line art is wall-mounted anyway."""
from django.db import migrations


def mark(apps, schema_editor):
    for name in ("HoneycombQuote", "HoneycombUnit"):
        Model = apps.get_model("honeycomb", name)
        for row in Model.objects.only("pk", "settings").iterator():
            settings = dict(row.settings or {})
            if settings.get("style", "honeycomb") == "honeycomb" and settings.get("mount") != "wall":
                settings["mount"] = "wall"
                Model.objects.filter(pk=row.pk).update(settings=settings)


def unmark(apps, schema_editor):
    for name in ("HoneycombQuote", "HoneycombUnit"):
        Model = apps.get_model("honeycomb", name)
        for row in Model.objects.only("pk", "settings").iterator():
            settings = dict(row.settings or {})
            if settings.pop("mount", None) is not None:
                Model.objects.filter(pk=row.pk).update(settings=settings)


class Migration(migrations.Migration):
    dependencies = [("honeycomb", "0011_drop_addon_price")]
    operations = [migrations.RunPython(mark, unmark)]
