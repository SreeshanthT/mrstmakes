"""Slicer profiles: named, versioned presets that slicing uses (docs/05 "slicer_profile"; #237).

A profile starts from a flattened base preset in production/slicer_profiles/ (output of
slicer/flatten_profiles.py). An edit never changes a saved version: `new_version` saves the next one and
points the profile at it, so a quote or print file keeps the settings it was sliced with.
"""
from __future__ import annotations

import json
from pathlib import Path

from django.db import transaction
from django.db.models import Max

from apps.core import audit
from apps.core.exceptions import DomainError

from .models import SlicerProfile, SlicerProfileVersion

PRESETS_DIR = Path(__file__).resolve().parent / "slicer_profiles"
KINDS = ("machine", "process", "filament")
# what lithophanes are sliced with until per-product settings and per-size choices come (#239)
LITHOPHANE = {"machine": "Bambu Lab A1 0.4 nozzle", "process": "Lithophane 0.12 mm", "filament": "PLA Basic"}


def base_settings(preset: str) -> dict:
    """The flattened base preset `preset` (a file name in slicer_profiles/)."""
    path = PRESETS_DIR / preset
    if Path(preset).name != preset or path.suffix != ".json" or not path.is_file():
        raise DomainError("unknown_base_preset", f"There is no base preset called {preset!r}.",
                          {"base_preset": preset}, status_code=400)
    return json.loads(path.read_text(encoding="utf-8"))


def new_version(*, actor, profile: SlicerProfile, overrides: dict, note: str = "") -> SlicerProfileVersion:
    """Save the profile's next version: its base preset with `overrides` on top. The previous versions stay
    as they were. Checking the keys and value types is the edit API's job (#238)."""
    with transaction.atomic():
        profile = SlicerProfile.objects.select_for_update().get(pk=profile.pk)
        settings = {**base_settings(profile.base_preset), **overrides}
        number = (profile.versions.aggregate(n=Max("number"))["n"] or 0) + 1
        version = SlicerProfileVersion.objects.create(
            profile=profile, number=number, overrides=dict(overrides), settings=settings, note=note[:300],
            created_by=actor if getattr(actor, "pk", None) else None)
        before = {"current": profile.current_id}
        profile.current = version
        profile.save(update_fields=["current", "updated_at"])
        audit.log(actor, "update", "slicer_profile", profile.pk, before,
                  {"current": version.pk, "number": number, "overrides": sorted(overrides)})
    return version


def lithophane_profiles() -> dict[str, SlicerProfileVersion]:
    """The current versions lithophanes are sliced with, by kind."""
    found = {p.name: p for p in SlicerProfile.objects.select_related("current").filter(name__in=LITHOPHANE.values())}
    chosen = {}
    for kind, name in LITHOPHANE.items():
        profile = found.get(name)
        if profile is None or profile.current is None or profile.kind != kind or not profile.active:
            raise DomainError("slicer_profile_missing", f"The {kind} profile {name!r} is missing or inactive.",
                              {"profile": name})
        chosen[kind] = profile.current
    return chosen


def version_ids(profiles: dict[str, SlicerProfileVersion]) -> dict[str, int]:
    """What a quote, design slice or unit records: the version id per kind."""
    return {kind: version.pk for kind, version in profiles.items()}
