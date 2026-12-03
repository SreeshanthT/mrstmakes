"""Re-fit the instant estimate to the current print profiles (docs/05 "Lithophane estimate"; #241).

The store's instant estimate is a formula with fitted settings (production.services.estimate_lithophane):
grams = volume x density x flow; minutes = a + b x grams + c x layers + d x detail. The settings were fitted in
the #152 spike on the seeded profiles. After a profile change that moves grams or minutes, this slices a fixed
set of panels with the current default profiles and fits them again, the same way slicer/calibrate.py did.
It runs where the slicer is (`python manage.py calibrate_estimate lithophane` on the slicer worker).
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

from apps.core.exceptions import DomainError

SET_DIR = Path(__file__).resolve().parent / "calibration"
# (image, sizes): the store's sample portrait and three geometry patterns, at the spike's sizes (width x height mm)
LITHOPHANE_SET = [
    ("portrait.jpg", [(100, 150), (150, 200), (200, 250), (150, 100), (80, 80)]),
    ("gradient.png", [(100, 150), (200, 250)]),
    ("noise.png", [(150, 200)]),
    ("rings.png", [(150, 100), (80, 80)]),
]
MIN_SLICES = 6
RECORD_KEY = "lithophane_calibration"  # system setting: {at, profiles, slices, grams/minutes error}
PRODUCTS = ("lithophane", "honeycomb")


@dataclass
class Sample:
    name: str
    volume_mm3: float
    layers: int
    detail_mm: float
    grams: float  # from the slice
    minutes: int  # from the slice


def _float(value) -> float:
    return float(value[0] if isinstance(value, list) else value)


def _profile_number(version, key: str, fallback=None) -> float:
    """A number from a profile version's settings, or a clear calibration_failed naming the profile."""
    raw = version.settings.get(key, fallback)
    try:
        value = _float(raw)
    except (TypeError, ValueError, IndexError):
        value = float("nan")
    if not math.isfinite(value) or value <= 0:
        raise DomainError("calibration_failed", f"{version.profile.name} v{version.number} has no usable {key} "
                          f"({raw!r})", status_code=409)
    return value


def slice_set(profiles: dict, layer_mm: float, log=print) -> tuple[list[Sample], list[str]]:
    """Build and slice every panel of the set with `profiles`; failures are listed, not fatal."""
    from apps.production import lithophane_geometry as geo
    from apps.production.slicer import slice_stl

    samples, failed = [], []
    for image, sizes in LITHOPHANE_SET:
        data = (SET_DIR / image).read_bytes()
        for width, height in sizes:
            name = f"{Path(image).stem} {width}x{height}"
            try:
                params = geo.LithophaneParams(width_mm=width, height_mm=height)
                hm = geo.heightmap(data, params, geo.DEFAULT_MM_PER_PX)
                stats = geo.stats(hm, params)
                sliced = slice_stl(geo.to_stl(hm, params, standing=True), profiles=profiles)
            except Exception as exc:  # noqa: BLE001 - one panel failing still leaves a fit from the others
                reason = getattr(exc, "reason", "") or f"{type(exc).__name__}: {exc}"
                failed.append(f"{name}: {reason}")
                log(f"  {name}: FAILED {reason}")
                continue
            sample = Sample(name=name, volume_mm3=float(stats["volume_mm3"]), layers=math.ceil(height / layer_mm),
                            detail_mm=float(stats["detail_mm"]), grams=float(sliced.grams), minutes=int(sliced.minutes))
            samples.append(sample)
            log(f"  {name}: {sample.grams:.2f} g, {sample.minutes} min")
    return samples, failed


def fit(samples: list[Sample], density: float) -> dict:
    """Flow (least squares through 0 on volume x density) and the minutes coefficients, plus the estimate's
    errors on the set: what the store would have quoted against what was sliced."""
    import numpy as np

    vol = np.array([s.volume_mm3 / 1000 for s in samples])  # cm3
    grams = np.array([s.grams for s in samples])
    minutes = np.array([s.minutes for s in samples], dtype=float)
    layers = np.array([s.layers for s in samples], dtype=float)
    detail = np.array([s.detail_mm for s in samples])
    flow = float(np.sum(vol * density * grams) / np.sum((vol * density) ** 2))
    coef, *_ = np.linalg.lstsq(np.column_stack([np.ones_like(grams), grams, layers, detail]), minutes, rcond=None)
    g_pred = vol * density * flow  # the estimate only knows the predicted grams
    m_pred = np.column_stack([np.ones_like(grams), g_pred, layers, detail]) @ coef
    g_err = np.abs(g_pred - grams) / grams * 100
    m_err = np.abs(m_pred - minutes) / minutes * 100
    return {
        "flow": flow, "a": float(coef[0]), "b": float(coef[1]), "c": float(coef[2]), "d": float(coef[3]),
        "grams_error_pct": {"mean": round(float(g_err.mean()), 1), "max": round(float(g_err.max()), 1)},
        "minutes_error_pct": {"mean": round(float(m_err.mean()), 1), "max": round(float(m_err.max()), 1)},
    }


def calibrate(product: str, *, actor=None, dry_run=False, log=print) -> dict:
    """Slice the calibration set with the current default profiles, fit, and (unless `dry_run`) save the
    estimate settings (audited, like an Owner edit) with a record of the profile versions used."""
    from django.db import transaction
    from django.utils import timezone

    from apps.core.models import Setting
    from apps.core.services import get_setting, parse_setting, update_settings

    from .profiles import lithophane_profiles, version_ids

    if product == "honeycomb":
        raise DomainError("not_available", "Honeycomb has no instant estimate yet; its calibration comes with it "
                          "(P2.10 \"Instant estimate\")", status_code=400)
    if product != "lithophane":
        raise DomainError("validation_error", f"Unknown product {product!r}: use lithophane or honeycomb",
                          status_code=400)
    profiles = lithophane_profiles()
    # a filament profile without a density keeps the current setting (only density x flow matters)
    density = _profile_number(profiles["filament"], "filament_density", get_setting("lithophane_density"))
    layer_mm = _profile_number(profiles["process"], "layer_height")
    log(f"Slicing {sum(len(s) for _, s in LITHOPHANE_SET)} panels with "
        + ", ".join(f"{v.profile.name} v{v.number}" for v in profiles.values()))
    samples, failed = slice_set(profiles, layer_mm, log=log)
    if len(samples) < MIN_SLICES:
        raise DomainError("calibration_failed", f"Only {len(samples)} panels sliced (at least {MIN_SLICES} are "
                          f"needed): {'; '.join(failed) or 'none'}", status_code=409)
    result = fit(samples, density)
    changes = {
        "lithophane_density": str(round(density, 6)), "lithophane_flow_factor": str(round(result["flow"], 6)),
        "lithophane_layer_mm": str(round(layer_mm, 6)),
        "lithophane_minutes_a": str(round(result["a"], 6)), "lithophane_minutes_b": str(round(result["b"], 6)),
        "lithophane_minutes_c": str(round(result["c"], 6)), "lithophane_minutes_d": str(round(result["d"], 6)),
    }
    bad = {}
    for key, value in changes.items():  # a fit outside the settings' ranges means something went wrong
        try:
            parse_setting(key, value)
        except ValueError as exc:
            bad[key] = f"{value}: {exc}"
    report = {"settings": changes, "slices": len(samples), "failed": failed,
              "grams_error_pct": result["grams_error_pct"], "minutes_error_pct": result["minutes_error_pct"],
              "profiles": version_ids(profiles), "saved": False}
    if bad:
        raise DomainError("calibration_failed", "The fit is out of range, nothing saved: "
                          + "; ".join(f"{k} {v}" for k, v in bad.items()), status_code=409)
    if dry_run:
        return report
    with transaction.atomic():
        update_settings(actor=actor, changes=changes)
        record = {"at": timezone.now().isoformat(), "profiles": report["profiles"], "slices": len(samples),
                  "grams_error_pct": result["grams_error_pct"], "minutes_error_pct": result["minutes_error_pct"]}
        Setting.objects.update_or_create(key=RECORD_KEY, defaults={"value": json.dumps(record)})
    report["saved"] = True
    return report


def calibration_status(product: str = "lithophane") -> dict:
    """When the estimate was last calibrated, and whether the default profiles changed since (`stale`). Per-size
    profile choices do not count: the estimate is one formula for every size."""
    from apps.core.models import Setting

    from .profiles import resolve, version_ids

    if product != "lithophane":  # honeycomb has no instant estimate yet
        return {"calibrated_at": None, "stale": False, "profiles": None}
    row = Setting.objects.filter(key=RECORD_KEY).first()
    try:
        record = json.loads(row.value) if row else {}
    except (TypeError, ValueError):
        record = {}
    if not isinstance(record, dict):
        record = {}
    try:
        current = version_ids(resolve(product))
    except DomainError:
        current = None  # no profiles chosen: nothing to compare (slicing says so itself)
    # never calibrated against any versions: stale as soon as profiles exist
    stale = current is not None and record.get("profiles") != current
    return {"calibrated_at": record.get("at"), "stale": stale, "profiles": current}
