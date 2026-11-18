from django.db import migrations

PHASE_1_CHANNELS = [
    ("amazon", "marketplace"),
    ("flipkart", "marketplace"),
    ("whatsapp", "whatsapp"),
]


def seed_channels(apps, schema_editor):
    Channel = apps.get_model("sales", "Channel")
    for code, kind in PHASE_1_CHANNELS:
        # commission starts at 0; the Owner sets the real figure through the API
        Channel.objects.get_or_create(code=code, defaults={"kind": kind, "commission_pct": 0})


class Migration(migrations.Migration):
    dependencies = [("sales", "0001_initial")]

    operations = [migrations.RunPython(seed_channels, migrations.RunPython.noop)]
