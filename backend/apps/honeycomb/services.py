"""Honeycomb wall art: business rules (docs/honeycomb.md; docs/06 "/honeycomb/frame-sizes/")."""
from __future__ import annotations

import unicodedata
from decimal import Decimal

from django.db import IntegrityError, transaction
from rest_framework.exceptions import NotFound

from apps.core import audit
from apps.core.exceptions import DomainError

from . import engine
from .models import FrameSize

SIZE_FIELDS = ("name", "shape", "art_width_mm", "art_height_mm", "frame_width_mm", "allow_portrait",
               "allow_landscape", "addon_name", "addon_price", "product", "process_profile", "filament_profile",
               "active", "sort_order")
FKS = ("product", "process_profile", "filament_profile")


def _invalid(errors: dict) -> DomainError:
    return DomainError("validation_error", "Some inputs are not valid", errors, status_code=400)


def snapshot(size: FrameSize) -> dict:
    """As stored, whatever was passed ("12" and "12.0" are the same frame width)."""
    out = {}
    for f in SIZE_FIELDS:
        value = getattr(size, f"{f}_id" if f in FKS else f)
        field = FrameSize._meta.get_field(f)
        if field.get_internal_type() == "DecimalField" and value is not None:
            value = format(Decimal(value), f".{field.decimal_places}f")
        out[f] = value
    return out


def orientations(size: FrameSize) -> list[dict]:
    """Each offered orientation with what the panel needs to draw it and the printed size."""
    out = []
    for orient in size.orientations():
        spec = size.spec(orient)
        out.append({"orient": orient, "outer_mm": spec["outer"], "panels": spec["panels"], "split": spec["split"],
                    "origin": spec["origin"], "art_poly": spec["art_poly"], "outer_poly": spec["outer_poly"]})
    return out


def problem(size: FrameSize) -> str | None:
    """Why this size cannot be printed on the A1 (the engine's rule), or None."""
    return engine.spec_problem(size.spec("portrait"))


def _check(size: FrameSize, *, check_product: bool, check_profiles: bool = True) -> None:
    """The size's rules as 400s naming the field, before the database constraints would refuse it."""
    from apps.catalog.models import Product
    from apps.production.models import SlicerProfile

    errors = {}
    size.name = " ".join(unicodedata.normalize("NFC", size.name or "").split())
    size.addon_name = " ".join((size.addon_name or "").split())
    if not size.name:
        errors["name"] = ["This field may not be blank."]
    for field in ("art_width_mm", "art_height_mm"):
        if not Decimal("60") <= getattr(size, field) <= Decimal("480"):
            errors[field] = ["Between 60 and 480 mm."]
    if not Decimal("9") <= size.frame_width_mm <= Decimal("30"):
        errors["frame_width_mm"] = ["Between 9 and 30 mm (9 mm or more leaves room for the keyholes)."]
    if size.addon_price < 0:
        errors["addon_price"] = ["Cannot be negative."]
    sides_ok = "art_width_mm" not in errors and "art_height_mm" not in errors
    if not (size.allow_portrait or size.allow_landscape) and not (sides_ok and size.is_round):
        errors["allow_portrait"] = ["Allow at least one orientation."]
    if not errors:
        why = problem(size)
        if why:
            errors["art_width_mm"] = [why]
    if check_product:
        product = Product.objects.filter(pk=size.product_id).first()
        if product is None or product.deleted_at is not None or not (
                product.category == Product.Category.HONEYCOMB and product.tracking_level == Product.Tracking.UNIT):
            errors["product"] = ["Choose a unit-tracked honeycomb product."]
    for field, kind in (("process_profile", "process"), ("filament_profile", "filament")) if check_profiles else ():
        pk = getattr(size, f"{field}_id")
        # under a lock, so a profile made inactive at the same moment cannot be chosen (edit_profile locks it)
        profile = SlicerProfile.objects.select_for_update().filter(pk=pk).first() if pk else None
        if pk and (profile is None or profile.kind != kind or not profile.active):
            errors[field] = [f"Choose an active {kind} profile, or none for the honeycomb default."]
    if errors:
        raise _invalid(errors)
    taken = FrameSize.objects.filter(name__iexact=size.name, shape=size.shape).exclude(pk=size.pk).exists()
    if taken:
        raise _duplicate(size)


def _duplicate(size) -> DomainError:
    return DomainError("duplicate_name", f"A {size.get_shape_display().lower()} called {size.name} already exists.",
                       {"name": ["A size of this shape with this name already exists (any case)."]}, status_code=400)


def _save(size: FrameSize) -> None:
    try:
        with transaction.atomic():
            size.save()
    except IntegrityError as exc:
        if "frame_size_name_unique_per_shape" not in str(exc):
            raise
        raise _duplicate(size) from None


@transaction.atomic
def create_size(*, actor, **values) -> FrameSize:
    size = FrameSize(**{k: v for k, v in values.items() if k in SIZE_FIELDS})
    _check(size, check_product=True)
    _save(size)
    audit.log(actor, "create", "honeycomb_framesize", size.pk, None, snapshot(size))
    return size


@transaction.atomic
def update_size(*, actor, size_id, **changes) -> FrameSize:
    size = FrameSize.objects.select_for_update().filter(pk=size_id).first()
    if size is None:
        raise NotFound("Frame size not found.")
    before = snapshot(size)
    product_before = size.product_id
    profiles_before = (size.process_profile_id, size.filament_profile_id)
    for field, value in changes.items():
        if field in SIZE_FIELDS:
            setattr(size, field, value)
    # the product and the profiles are checked when they are chosen, so a size can still be made inactive if
    # one of them changed since
    _check(size, check_product=size.product_id != product_before,
           check_profiles=(size.process_profile_id, size.filament_profile_id) != profiles_before)
    _save(size)
    after = snapshot(size)
    changed = [k for k in after if after[k] != before[k]]
    if changed:
        audit.log(actor, "update", "honeycomb_framesize", size.pk, {k: before[k] for k in changed},
                  {k: after[k] for k in changed})
    return size
