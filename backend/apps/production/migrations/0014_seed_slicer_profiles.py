"""The three presets slicing used before profiles existed become version 1 of the first profiles, so
lithophane prices do not change (#237).

It reads the preset files as they are now, so never edit a file in slicer_profiles/ in place: add a new file
name and point a profile (or a new profile) at it instead."""
import json
from pathlib import Path

from django.db import migrations

PRESETS = Path(__file__).resolve().parent.parent / "slicer_profiles"
SEED = [
    ("Bambu Lab A1 0.4 nozzle", "machine", "machine_a1_0.4.json"),
    ("Lithophane 0.12 mm", "process", "process_lithophane.json"),
    ("PLA Basic", "filament", "filament_pla.json"),
]


def seed(apps, schema_editor):
    Profile = apps.get_model("production", "SlicerProfile")
    Version = apps.get_model("production", "SlicerProfileVersion")
    for name, kind, preset in SEED:
        if Profile.objects.filter(name=name).exists():
            continue
        profile = Profile.objects.create(name=name, kind=kind, base_preset=preset)
        settings = json.loads((PRESETS / preset).read_text(encoding="utf-8"))
        version = Version.objects.create(profile=profile, number=1, overrides={}, settings=settings,
                                         note="Preset used before profiles were editable.")
        profile.current = version
        profile.save(update_fields=["current"])


def unseed(apps, schema_editor):
    Profile = apps.get_model("production", "SlicerProfile")
    Version = apps.get_model("production", "SlicerProfileVersion")
    profiles = Profile.objects.filter(name__in=[name for name, _, _ in SEED])
    profiles.update(current=None)
    # raw deletes: the cascade checks of historical models trip over the profile <-> version cycle
    Version.objects.filter(profile__in=profiles)._raw_delete(schema_editor.connection.alias)
    profiles._raw_delete(schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [("production", "0013_slicer_profiles")]
    operations = [migrations.RunPython(seed, unseed)]
