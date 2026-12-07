"""Slicer profiles: named, versioned presets that slicing uses (docs/05 "slicer_profile"; #237).

A profile starts from a flattened base preset in production/slicer_profiles/ (output of
slicer/flatten_profiles.py). An edit never changes a saved version: `new_version` saves the next one and
points the profile at it, so a quote or print file keeps the settings it was sliced with.
"""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from django.db import IntegrityError, models, transaction
from django.db.models import Max

from apps.core import audit
from apps.core.exceptions import DomainError

from .models import SlicerProfile, SlicerProfileImport, SlicerProfileVersion

log = logging.getLogger(__name__)
PRESETS_DIR = Path(__file__).resolve().parent / "slicer_profiles"
KINDS = ("machine", "process", "filament")
# the default profile per product type: system Setting rows holding a profile id (GET/PATCH
# /slicer-profiles/defaults/; #239). A size may choose its own process and filament profile instead.
MACHINE_KEY = "slicer_machine_profile"
DEFAULT_KEYS = {
    MACHINE_KEY: "machine",
    "lithophane_process_profile": "process", "lithophane_filament_profile": "filament",
    "honeycomb_process_profile": "process", "honeycomb_filament_profile": "filament",
    "honeycomb_white_filament_profile": "filament",  # the white part of line art (#309)
}
PRODUCTS = ("lithophane", "honeycomb")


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


def defaults() -> dict[str, int | None]:
    """The default profile id per key (None: not chosen)."""
    from apps.core.models import Setting

    stored = dict(Setting.objects.filter(key__in=DEFAULT_KEYS).values_list("key", "value"))
    return {key: int(stored[key]) if stored.get(key, "").isdigit() else None for key in DEFAULT_KEYS}


def set_defaults(*, actor, changes: dict) -> dict[str, int | None]:
    """Point product-type defaults at profiles: each must exist, be active and be of the key's kind. None
    clears a honeycomb default; the machine and lithophane ones are always set (the store slices with them)."""
    from rest_framework.exceptions import ValidationError

    from apps.core.models import Setting

    if not isinstance(changes, dict):
        raise ValidationError({"non_field_errors": ["Send an object of default: profile id."]})
    with transaction.atomic():
        errors, clean = {}, {}
        for key, value in changes.items():
            if key not in DEFAULT_KEYS:
                errors[key] = ["Unknown default."]
                continue
            if value is None:
                if not key.startswith("honeycomb_"):
                    errors[key] = ["Choose a profile: lithophanes are sliced with it."]
                else:
                    clean[key] = None
                continue
            # locked, so a profile made inactive at the same moment cannot become a default (edit_profile locks it)
            is_id = isinstance(value, int) and not isinstance(value, bool)
            profile = SlicerProfile.objects.select_for_update().filter(pk=value).first() if is_id else None
            if profile is None or profile.kind != DEFAULT_KEYS[key] or not profile.active:
                errors[key] = [f"Choose an active {DEFAULT_KEYS[key]} profile."]
                continue
            clean[key] = profile.pk
        if errors:
            raise ValidationError(errors)
        before = defaults()
        for key, value in clean.items():
            if value is None:
                Setting.objects.filter(key=key).delete()
            else:
                Setting.objects.update_or_create(
                    key=key, defaults={"value": str(value),
                                       "updated_by": actor if getattr(actor, "pk", None) else None})
        after = defaults()
        changed = [k for k in after if after[k] != before[k]]
        if changed:
            audit.log(actor, "update", "core_setting", "slicer_profile_defaults", {k: before[k] for k in changed},
                      {k: after[k] for k in changed})
    return after


def resolve(product: str, size=None, colour: str | None = None) -> dict[str, SlicerProfileVersion]:
    """The current versions a `product` ("lithophane", "honeycomb") is sliced with, by kind: the size's own
    process or filament profile when it has one, otherwise the product type's default. `colour="white"` is the
    white part of a two-colour piece (honeycomb line art, #309): the frame's white filament, else its default."""
    chosen_ids = defaults()
    if colour == "white":
        filament = (getattr(size, "white_filament_profile_id", None)
                    or chosen_ids[f"{product}_white_filament_profile"])
    else:
        filament = getattr(size, "filament_profile_id", None) or chosen_ids[f"{product}_filament_profile"]
    wanted = {"machine": chosen_ids[MACHINE_KEY],
              "process": getattr(size, "process_profile_id", None) or chosen_ids[f"{product}_process_profile"],
              "filament": filament}
    found = SlicerProfile.objects.select_related("current").in_bulk([pk for pk in wanted.values() if pk])
    chosen = {}
    for kind, pk in wanted.items():
        profile = found.get(pk)
        if profile is None or profile.current is None or profile.kind != kind or not profile.active:
            name = profile.name if profile else "none chosen"
            raise DomainError("slicer_profile_missing", f"The {kind} profile for {product} ({name}) is missing or "
                              "inactive; choose one under Print profiles", {"product": product, "kind": kind})
        chosen[kind] = profile.current
    return chosen


def lithophane_profiles(size=None) -> dict[str, SlicerProfileVersion]:
    """The current versions lithophanes of `size` are sliced with, by kind."""
    return resolve("lithophane", size)


def in_use(profile) -> bool:
    """A default, a lithophane size or a honeycomb frame size points at it, so slicing needs it."""
    from apps.catalog.models import LithophaneSize
    from apps.honeycomb.models import FrameSize

    chosen = models.Q(process_profile=profile) | models.Q(filament_profile=profile)
    return (profile.pk in defaults().values() or LithophaneSize.objects.filter(chosen).exists()
            or FrameSize.objects.filter(chosen | models.Q(white_filament_profile=profile)).exists())


def version_ids(profiles: dict[str, SlicerProfileVersion]) -> dict[str, int]:
    """What a quote, design slice or unit records: the version id per kind."""
    return {kind: version.pk for kind, version in profiles.items()}


# ---- editing (docs/06 "/slicer-profiles/"; #238) ---------------------------------------------------------------

# keys that say what a preset is, not how it prints: never overridden (the CLI matches printer and presets by them)
METADATA = frozenset({
    "name", "from", "inherits", "base_id", "setting_id", "version", "instantiation", "type",
    "compatible_printers", "compatible_printers_condition", "compatible_prints", "compatible_prints_condition",
    "print_settings_id", "filament_settings_id", "printer_settings_id", "is_custom_defined", "description",
})
NUMBER = re.compile(r"^-?\d+(\.\d+)?$")
PERCENT = re.compile(r"^-?\d+(\.\d+)?%$")
MAX_PRESET_BYTES = 1024 * 1024

INFILL = ["zig-zag", "monotonic", "rectilinear", "alignedrectilinear", "grid", "line", "cubic", "triangles",
          "tri-hexagon", "gyroid", "honeycomb", "3dhoneycomb", "adaptivecubic", "supportcubic", "lightning",
          "concentric", "hilbertcurve", "archimedeanchords", "octagramspiral", "crosshatch"]
# the common Bambu Studio settings, with stricter checks than the generic ones; the admin panel builds its form
# from these (GET /slicer-profiles/fields/). Anything else goes in the Advanced box and gets the generic checks.
CURATED = {
    "process": {
        "layer_height": {"label": "Layer height", "type": "number", "min": 0.04, "max": 0.4, "unit": "mm"},
        "initial_layer_print_height": {"label": "First layer height", "type": "number", "min": 0.04, "max": 0.5,
                                       "unit": "mm"},
        "wall_loops": {"label": "Wall loops", "type": "int", "min": 0, "max": 20},
        "wall_generator": {"label": "Wall generator", "type": "choice", "choices": ["classic", "arachne"]},
        "detect_thin_wall": {"label": "Detect thin walls", "type": "bool"},
        "top_shell_layers": {"label": "Top shell layers", "type": "int", "min": 0, "max": 50},
        "bottom_shell_layers": {"label": "Bottom shell layers", "type": "int", "min": 0, "max": 50},
        "sparse_infill_density": {"label": "Infill density", "type": "percent", "min": 0, "max": 100, "unit": "%"},
        "sparse_infill_pattern": {"label": "Infill pattern", "type": "choice", "choices": INFILL},
        "outer_wall_speed": {"label": "Outer wall speed", "type": "number", "min": 5, "max": 1000, "unit": "mm/s"},
        "inner_wall_speed": {"label": "Inner wall speed", "type": "number", "min": 5, "max": 1000, "unit": "mm/s"},
        "initial_layer_speed": {"label": "First layer speed", "type": "number", "min": 5, "max": 500,
                                "unit": "mm/s"},
        "initial_layer_line_width": {"label": "First layer line width", "type": "number", "min": 0.1, "max": 2,
                                     "unit": "mm", "percent_ok": True},
        "elefant_foot_compensation": {"label": "Elephant foot compensation", "type": "number", "min": 0, "max": 1,
                                      "unit": "mm"},
        "reduce_crossing_wall": {"label": "Avoid crossing walls", "type": "bool"},
        "brim_type": {"label": "Brim", "type": "choice",
                      "choices": ["auto_brim", "brim_ears", "outer_only", "inner_only", "outer_and_inner",
                                  "no_brim"]},
        "brim_width": {"label": "Brim width", "type": "number", "min": 0, "max": 50, "unit": "mm"},
        "seam_position": {"label": "Seam position", "type": "choice",
                          "choices": ["nearest", "aligned", "back", "random"]},
    },
    "filament": {
        "nozzle_temperature": {"label": "Nozzle temperature", "type": "int", "min": 150, "max": 320, "unit": "°C"},
        "nozzle_temperature_initial_layer": {"label": "First layer nozzle temperature", "type": "int", "min": 150,
                                             "max": 320, "unit": "°C"},
        "hot_plate_temp": {"label": "Bed temperature", "type": "int", "min": 0, "max": 120, "unit": "°C"},
        "hot_plate_temp_initial_layer": {"label": "First layer bed temperature", "type": "int", "min": 0,
                                         "max": 120, "unit": "°C"},
        "filament_flow_ratio": {"label": "Flow ratio", "type": "number", "min": 0.5, "max": 1.5},
    },
    "machine": {},
}


def base_presets() -> list[dict]:
    """The bundled base presets; the kind is the file name's prefix (machine_…, process_…, filament_…)."""
    out = []
    for path in sorted(PRESETS_DIR.glob("*.json")):
        kind = path.name.split("_", 1)[0]
        if kind in KINDS:
            out.append({"file": path.name, "kind": kind, "name": base_settings(path.name).get("name", path.stem)})
    return out


def _preset_kind(preset: str) -> str:
    return preset.split("_", 1)[0]


def _check_scalar(key: str, base, value, spec: dict | None) -> str:
    """One value, in the slicer's own form (a string)."""
    if isinstance(value, bool):
        value = "1" if value else "0"
    if isinstance(value, (int, float)):
        value = repr(value) if isinstance(value, float) else str(value)
    if not isinstance(value, str):
        raise ValueError("must be text or a number")
    value = value.strip()
    if len(value) > 2000:
        raise ValueError("is too long")
    if spec:
        kind = spec["type"]
        if kind == "choice":
            if value not in spec["choices"]:
                raise ValueError(f"must be one of {', '.join(spec['choices'])}")
            return value
        if kind == "bool":
            if value not in ("0", "1"):
                raise ValueError("must be 0 or 1")
            return value
        if spec.get("percent_ok") and value.endswith("%"):  # Bambu takes a line width in mm or % of the nozzle
            if not NUMBER.match(value[:-1]) or not 1 <= float(value[:-1]) <= 500:
                raise ValueError("must be a percentage between 1% and 500%")
            return value
        text = value[:-1] if kind == "percent" and value.endswith("%") else value
        if not NUMBER.match(text) or (kind == "int" and "." in text):
            raise ValueError("must be a whole number" if kind == "int" else "must be a number")
        number = float(text)
        if not spec["min"] <= number <= spec["max"]:
            raise ValueError(f"must be between {spec['min']:g} and {spec['max']:g}")
        return f"{text}%" if kind == "percent" else text
    if isinstance(base, str) and PERCENT.match(base):
        if not PERCENT.match(value):
            raise ValueError("must be a percentage, like 15%")
    elif isinstance(base, str) and NUMBER.match(base):
        if not NUMBER.match(value):
            raise ValueError("must be a number")
    return value


def check_overrides(base: dict, overrides, kind: str) -> dict:
    """The overrides checked against the base preset and put in the slicer's form. Raises a 400
    validation_error naming every bad key."""
    from rest_framework.exceptions import ValidationError

    if not isinstance(overrides, dict):
        raise ValidationError({"overrides": ["Must be an object of setting: value."]})
    curated, clean, errors = CURATED.get(kind, {}), {}, {}
    for key, value in overrides.items():
        if key in METADATA:
            errors[key] = "This setting says what the preset is and cannot be changed."
            continue
        if key not in base:
            errors[key] = "The base preset has no such setting."
            continue
        old, spec = base[key], curated.get(key)
        try:
            if isinstance(old, list):
                items = value if isinstance(value, list) else [value] * max(len(old), 1)
                if old and len(items) != len(old):  # an empty base list (e.g. bed_exclude_area) takes any length
                    raise ValueError(f"must have {len(old)} value(s)")
                if len(items) > 64:
                    raise ValueError("has too many values")
                clean[key] = [_check_scalar(key, old[0] if old else "", v, spec) for v in items]
            elif isinstance(old, str):
                if isinstance(value, (list, dict)):
                    raise ValueError("must be a single value")
                clean[key] = _check_scalar(key, old, value, spec)
            else:
                raise ValueError("cannot be changed here")
        except ValueError as exc:
            errors[key] = f"{key} {exc}."
    if errors:
        raise ValidationError({"overrides": errors})
    return clean


def error_text(exc) -> str:
    """A ValidationError's detail as "key: message; …" for staff, not Python reprs."""
    detail = getattr(exc, "detail", None)
    if detail is None:
        return str(exc)
    parts = []

    def walk(value, key=""):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for v in value:
                walk(v, key)
        else:
            text = str(value)
            parts.append(text if not key or text.startswith(key) else f"{key}: {text}")
    walk(detail)
    return "; ".join(parts)


NAME_TAKEN = "A profile with this name already exists."


def _name_taken():
    from rest_framework.exceptions import ValidationError

    return ValidationError({"name": [NAME_TAKEN]})


def create_profile(*, actor, name: str, kind: str, base_preset: str, overrides: dict, note: str = "")\
        -> SlicerProfile:
    from rest_framework.exceptions import ValidationError

    base = base_settings(base_preset)
    if _preset_kind(base_preset) != kind:
        raise ValidationError({"base_preset": [f"{base_preset} is not a {kind} preset."]})
    clean = check_overrides(base, overrides, kind)
    with transaction.atomic():
        if SlicerProfile.objects.filter(name__iexact=name).exists():
            raise _name_taken()
        try:
            with transaction.atomic():  # the unique index (any case) decides when two saves race
                profile = SlicerProfile.objects.create(name=name, kind=kind, base_preset=base_preset)
        except IntegrityError as exc:
            raise _name_taken() from exc
        audit.log(actor, "create", "slicer_profile", profile.pk, None,
                  {"name": name, "kind": kind, "base_preset": base_preset})
        new_version(actor=actor, profile=profile, overrides=clean, note=note or "Created.")
    profile.refresh_from_db()
    return profile


def edit_profile(*, actor, profile: SlicerProfile, overrides=None, note: str = "", name=None, active=None)\
        -> SlicerProfile:
    """New overrides save a new version (they replace the previous set); a name or active change does not.
    A profile a default or a size uses is never made inactive (slicing would fail)."""
    with transaction.atomic():
        profile = SlicerProfile.objects.select_for_update().get(pk=profile.pk)
        before = {"name": profile.name, "active": profile.active}
        if active is False and profile.active and in_use(profile):
            raise DomainError("profile_in_use", f"{profile.name} is a default or chosen by a size: choose another "
                              "profile there first", {"profile": profile.pk})
        if name is not None and name != profile.name:
            if SlicerProfile.objects.filter(name__iexact=name).exclude(pk=profile.pk).exists():
                raise _name_taken()
            profile.name = name
        if active is not None:
            profile.active = active
        after = {"name": profile.name, "active": profile.active}
        if after != before:
            try:
                with transaction.atomic():
                    profile.save(update_fields=["name", "active", "updated_at"])
            except IntegrityError as exc:
                raise _name_taken() from exc
            audit.log(actor, "update", "slicer_profile", profile.pk, before, after)
        if overrides is not None:
            clean = check_overrides(base_settings(profile.base_preset), overrides, profile.kind)
            if clean != (profile.current.overrides if profile.current else None):
                new_version(actor=actor, profile=profile, overrides=clean, note=note)
    profile.refresh_from_db()
    return profile


# ---- importing a Bambu Studio user preset (runs on the slicer worker, which has the system presets) ---------

def _index(folder: Path) -> dict:
    by_name = {}
    for path in folder.rglob("*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            continue
        if isinstance(data, dict) and isinstance(data.get("name"), str):
            by_name[data["name"]] = data
    return by_name


def flatten(preset: dict, folder: Path) -> dict:
    """`preset` with its `inherits` chain resolved against the system presets in `folder` (the logic of
    slicer/flatten_profiles.py). Raises ValueError for an unknown or looping parent."""
    presets, chain, seen = None, [preset], set()
    parent = preset.get("inherits")
    while parent:
        if not isinstance(parent, str):
            raise ValueError("Its `inherits` must be the name of a preset.")
        if presets is None:
            if not folder.is_dir():
                raise ValueError(f"The slicer's system presets are not available on this worker ({folder}).")
            presets = _index(folder)
        if parent in seen or parent not in presets:
            raise ValueError(f"The preset it is based on ({parent!r}) is not one of the slicer's system presets.")
        seen.add(parent)
        chain.append(presets[parent])
        parent = presets[parent].get("inherits")
    flat = {}
    for data in reversed(chain):
        flat.update(data)
    return flat


def start_import(*, actor, name: str, kind: str, preset: dict) -> SlicerProfileImport:
    from rest_framework.exceptions import ValidationError

    from . import tasks

    if len(json.dumps(preset)) > MAX_PRESET_BYTES:
        raise ValidationError({"preset": ["The preset file is larger than 1 MB."]})
    if SlicerProfile.objects.filter(name__iexact=name).exists():
        raise _name_taken()
    with transaction.atomic():
        row = SlicerProfileImport.objects.create(name=name, kind=kind, preset=preset,
                                                 created_by=actor if getattr(actor, "pk", None) else None)
        audit.log(actor, "create", "slicer_profile_import", row.pk, None, {"name": name, "kind": kind})
        transaction.on_commit(lambda: tasks.import_slicer_preset.delay(row.pk))
    return row


def run_import(import_id: int) -> str:
    """Flatten the uploaded preset, keep what differs from the bundled base preset of its kind as overrides, and
    make a profile with them as version 1. A setting the base does not have, or whose value is refused, is left
    out and listed with the reason; the rest still make the profile."""
    from django.conf import settings
    from rest_framework.exceptions import ValidationError

    row = SlicerProfileImport.objects.filter(pk=import_id, status=SlicerProfileImport.Status.PENDING).first()
    if row is None:
        return "skipped"
    try:
        bases = [p["file"] for p in base_presets() if p["kind"] == row.kind]
        if not bases:
            raise ValueError(f"There is no bundled {row.kind} base preset.")
        base = base_settings(bases[0])
        flat = flatten(row.preset, Path(settings.SLICER_SYSTEM_PRESETS_DIR) / row.kind)
        overrides, dropped = {}, []
        for key in sorted(flat):
            if key in METADATA:
                continue
            if key not in base:
                dropped.append({"key": key, "reason": "The base preset has no such setting."})
            elif base[key] != flat[key]:
                try:
                    overrides.update(check_overrides(base, {key: flat[key]}, row.kind))
                except ValidationError as exc:
                    dropped.append({"key": key, "reason": error_text(exc)[:300]})
        source = row.preset.get("name") if isinstance(row.preset.get("name"), str) else "a preset"
        profile = create_profile(actor=row.created_by, name=row.name, kind=row.kind, base_preset=bases[0],
                                 overrides=overrides, note=f"Imported from {source}"[:299] + ".")
    except Exception as exc:  # noqa: BLE001 - an import always ends done or failed, never stuck pending
        if isinstance(exc, (ValueError, ValidationError, DomainError)):
            reason = error_text(exc)
        else:
            log.exception("Slicer preset import %s failed", import_id)
            reason = f"The import failed unexpectedly ({type(exc).__name__}); try again or ask for help."
        row.status, row.failure_reason = SlicerProfileImport.Status.FAILED, reason[:500]
        row.save(update_fields=["status", "failure_reason", "updated_at"])
        return "failed"
    row.status, row.profile, row.dropped_keys = SlicerProfileImport.Status.DONE, profile, dropped
    row.save(update_fields=["status", "profile", "dropped_keys", "updated_at"])
    return "done"
