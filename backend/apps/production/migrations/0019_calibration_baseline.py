"""#241: the estimate settings in core DEFAULTS were fitted (#152) on the presets seeded as version 1, so those
versions are recorded as the last calibration; the Settings page flags the estimate once a default profile moves
on from them."""
import json

from django.db import migrations

KEYS = {"slicer_machine_profile": "machine", "lithophane_process_profile": "process",
        "lithophane_filament_profile": "filament"}


def record(apps, schema_editor):
    Setting = apps.get_model("core", "Setting")
    Profile = apps.get_model("production", "SlicerProfile")
    Version = apps.get_model("production", "SlicerProfileVersion")
    if Setting.objects.filter(key="lithophane_calibration").exists():
        return
    chosen = dict(Setting.objects.filter(key__in=KEYS).values_list("key", "value"))
    profiles = {}
    for key, kind in KEYS.items():
        profile = Profile.objects.filter(pk=int(chosen[key])).first() if chosen.get(key, "").isdigit() else None
        # version 1 is what the defaults were fitted on: a profile edited since then shows as stale at once
        first = Version.objects.filter(profile=profile, number=1).first() if profile else None
        if first is None:
            return  # nothing to record against: the page shows the estimate as not calibrated
        profiles[kind] = first.pk
    Setting.objects.create(key="lithophane_calibration", value=json.dumps(
        {"at": None, "profiles": profiles, "note": "Fitted in the #152 spike on the seeded presets."}))


def unrecord(apps, schema_editor):
    """Only the baseline goes: a record written by a real calibrate_estimate run is kept."""
    Setting = apps.get_model("core", "Setting")
    row = Setting.objects.filter(key="lithophane_calibration").first()
    if row is not None and json.loads(row.value or "{}").get("at") is None:
        row.delete()


class Migration(migrations.Migration):
    dependencies = [("production", "0018_default_slicer_profiles")]
    operations = [migrations.RunPython(record, unrecord)]
