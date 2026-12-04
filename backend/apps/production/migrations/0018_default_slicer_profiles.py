"""#239: the machine and lithophane defaults point at the profiles seeded in 0014, so slicing is unchanged.
Honeycomb defaults stay empty until its profiles exist."""
from django.db import migrations

SEEDED = {"slicer_machine_profile": "Bambu Lab A1 0.4 nozzle",
          "lithophane_process_profile": "Lithophane 0.12 mm",
          "lithophane_filament_profile": "PLA Basic"}


def point(apps, schema_editor):
    Profile = apps.get_model("production", "SlicerProfile")
    Setting = apps.get_model("core", "Setting")
    for key, name in SEEDED.items():
        profile = Profile.objects.filter(name=name).first()
        if profile is not None and not Setting.objects.filter(key=key).exists():
            Setting.objects.create(key=key, value=str(profile.pk))


def unpoint(apps, schema_editor):
    apps.get_model("core", "Setting").objects.filter(key__in=SEEDED).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0007_seed_tariff_follows_setting"), ("production", "0017_slicer_profile_name_any_case")]
    operations = [migrations.RunPython(point, unpoint)]
