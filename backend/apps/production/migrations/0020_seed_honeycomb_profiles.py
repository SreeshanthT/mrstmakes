"""#243: the honeycomb print profiles, from the old app's printing guide (docs/honeycomb.md "Printing"), on the
standard 0.20 mm process and Bambu PLA Matte presets; they become the honeycomb defaults. The guide's values are
overrides, so they can be tuned on the Print profiles page."""
import json
from pathlib import Path

from django.db import migrations

PRESETS = Path(__file__).resolve().parent.parent / "slicer_profiles"
SEED = [
    ("Honeycomb 0.20 mm", "process", "process_standard_0.20.json", "honeycomb_process_profile", {
        "wall_generator": "arachne", "detect_thin_wall": "1", "sparse_infill_pattern": "gyroid",
        "reduce_crossing_wall": "1", "initial_layer_line_width": "0.42", "elefant_foot_compensation": "0.15",
        "outer_wall_speed": ["70"], "inner_wall_speed": ["120"], "initial_layer_speed": ["30"],
    }),
    ("Matte black PLA", "filament", "filament_pla_matte.json", "honeycomb_filament_profile", {
        "nozzle_temperature": ["215"], "nozzle_temperature_initial_layer": ["215"],
        "hot_plate_temp": ["60"], "hot_plate_temp_initial_layer": ["60"],
        "fan_min_speed": ["100"], "fan_max_speed": ["100"],  # the guide: full part cooling after the first layers
    }),
]


def seed(apps, schema_editor):
    Profile = apps.get_model("production", "SlicerProfile")
    Version = apps.get_model("production", "SlicerProfileVersion")
    Setting = apps.get_model("core", "Setting")
    for name, kind, preset, default_key, overrides in SEED:
        profile = Profile.objects.filter(name__iexact=name).first()
        if profile is None:
            profile = Profile.objects.create(name=name, kind=kind, base_preset=preset)
            settings = {**json.loads((PRESETS / preset).read_text(encoding="utf-8")), **overrides}
            version = Version.objects.create(profile=profile, number=1, overrides=overrides, settings=settings,
                                             note=NOTE)
            profile.current = version
            profile.save(update_fields=["current"])
        if not Setting.objects.filter(key=default_key).exists():
            Setting.objects.create(key=default_key, value=str(profile.pk))


NOTE = "From the honeycomb printing guide."


def unseed(apps, schema_editor):
    """Undo only what seed made: profiles whose version 1 is the seeded one, and defaults pointing at them."""
    Profile = apps.get_model("production", "SlicerProfile")
    Version = apps.get_model("production", "SlicerProfileVersion")
    Setting = apps.get_model("core", "Setting")
    seeded = Version.objects.filter(profile__name__in=[s[0] for s in SEED], number=1, note=NOTE)
    ids = list(seeded.values_list("profile_id", flat=True))
    Setting.objects.filter(key__in=[s[3] for s in SEED], value__in=[str(pk) for pk in ids]).delete()
    profiles = Profile.objects.filter(pk__in=ids)
    profiles.update(current=None)
    # raw deletes: the cascade checks of historical models trip over the profile <-> version cycle
    Version.objects.filter(profile__in=profiles)._raw_delete(schema_editor.connection.alias)
    profiles._raw_delete(schema_editor.connection.alias)


class Migration(migrations.Migration):
    dependencies = [("production", "0019_calibration_baseline")]
    operations = [migrations.RunPython(seed, unseed)]
