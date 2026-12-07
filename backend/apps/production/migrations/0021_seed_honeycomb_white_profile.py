"""#309: the white filament of honeycomb line art (the white mesh part, printed with the black on the AMS), on the
Bambu PLA Matte preset with the same overrides as the black; it becomes the honeycomb white default. Tune it on
the Print profiles page, or give a frame its own."""
import json
from pathlib import Path

from django.db import migrations

PRESETS = Path(__file__).resolve().parent.parent / "slicer_profiles"
NAME, PRESET, KEY = "Matte white PLA", "filament_pla_matte.json", "honeycomb_white_filament_profile"
OVERRIDES = {
    "nozzle_temperature": ["215"], "nozzle_temperature_initial_layer": ["215"],
    "hot_plate_temp": ["60"], "hot_plate_temp_initial_layer": ["60"],
    "fan_min_speed": ["100"], "fan_max_speed": ["100"],
}
NOTE = "The white part of honeycomb line art."


def seed(apps, schema_editor):
    Profile = apps.get_model("production", "SlicerProfile")
    Version = apps.get_model("production", "SlicerProfileVersion")
    Setting = apps.get_model("core", "Setting")
    profile = Profile.objects.filter(name__iexact=NAME).first()
    if profile is None:
        profile = Profile.objects.create(name=NAME, kind="filament", base_preset=PRESET)
        settings = {**json.loads((PRESETS / PRESET).read_text(encoding="utf-8")), **OVERRIDES}
        version = Version.objects.create(profile=profile, number=1, overrides=OVERRIDES, settings=settings, note=NOTE)
        profile.current = version
        profile.save(update_fields=["current"])
    if not Setting.objects.filter(key=KEY).exists():
        Setting.objects.create(key=KEY, value=str(profile.pk))


def unseed(apps, schema_editor):
    """Undo only what seed made (the 0020 pattern)."""
    Profile = apps.get_model("production", "SlicerProfile")
    Version = apps.get_model("production", "SlicerProfileVersion")
    Setting = apps.get_model("core", "Setting")
    ids = list(Version.objects.filter(profile__name=NAME, number=1, note=NOTE).values_list("profile_id", flat=True))
    Setting.objects.filter(key=KEY, value__in=[str(pk) for pk in ids]).delete()
    profiles = Profile.objects.filter(pk__in=ids)
    profiles.update(current=None)
    Version.objects.filter(profile__in=profiles)._raw_delete(schema_editor.connection.alias)
    profiles._raw_delete(schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [("production", "0020_seed_honeycomb_profiles")]
    operations = [migrations.RunPython(seed, unseed)]
