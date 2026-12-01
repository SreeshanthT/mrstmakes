from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction

from . import audit
from .exceptions import DomainError
from .models import Setting

DEFAULTS = {
    "profit_pct": "30",
    "packing_cost": "10.00",
    "own_time_per_unit": "0.00",
    "wear_per_unit": "0.00",  # optional flat extra per unit; printer wear (parts too) is charged per print hour
    "shipping_cost_per_unit": "60.00",
    "price_ending": "9",  # suggested prices round up to a whole number ending in this digit
    "gst_on_fees_pct": "18",  # GST the channel charges on its commission
    "store_gst_pct": "0",  # GST included in own-store prices; 0 until a GSTIN is registered
    "lithophane_return_window_days": "7",  # customer photos are deleted this long after delivery
    "channel_stock_buffer": "1",  # units held back from marketplace stock figures
    "spool_low_grams": "100",  # the dashboard lists spools with less filament than this
    # Lithophane instant estimate (docs/05 "Lithophane estimate"; fitted in slicer/README.md)
    "lithophane_density": "1.24",  # g/cm3 of the filament
    "lithophane_flow_factor": "0.964300",
    "lithophane_minutes_a": "-4.472180",
    "lithophane_minutes_b": "1.878540",  # minutes per gram
    "lithophane_minutes_c": "0.048320",  # minutes per layer
    "lithophane_minutes_d": "0.018570",  # minutes per mm of image detail
    "lithophane_layer_mm": "0.12",  # layer height of the lithophane profile
    "lithophane_cost_per_kg": "900.00",  # filament price used for store quotes
    "store_pricing_printer": "0",  # printer id whose watts and wear price store quotes; 0 = not set
    "lithophane_turnaround_days": "7",  # days from payment to dispatch, shown in the store
}


def get_setting(key: str, default=None) -> str:
    row = Setting.objects.filter(key=key).first()
    if row is not None:
        return row.value
    return DEFAULTS.get(key, default)


def get_decimal(key: str) -> Decimal:
    return Decimal(str(get_setting(key, "0")))


# kind, min, max per setting. Every key in DEFAULTS must have a rule (tested).
SETTING_RULES = {
    "profit_pct": ("decimal", Decimal("0"), Decimal("1000")),
    "packing_cost": ("decimal", Decimal("0"), Decimal("100000")),
    "own_time_per_unit": ("decimal", Decimal("0"), Decimal("100000")),
    "wear_per_unit": ("decimal", Decimal("0"), Decimal("100000")),
    "shipping_cost_per_unit": ("decimal", Decimal("0"), Decimal("100000")),
    "price_ending": ("integer", 0, 9),
    "gst_on_fees_pct": ("decimal", Decimal("0"), Decimal("100")),
    "store_gst_pct": ("decimal", Decimal("0"), Decimal("100")),
    "lithophane_return_window_days": ("integer", 0, 365),
    "channel_stock_buffer": ("integer", 0, 1000),
    "spool_low_grams": ("integer", 0, 10000),
    "lithophane_density": ("precise", Decimal("0.5"), Decimal("3")),
    "lithophane_flow_factor": ("precise", Decimal("0.5"), Decimal("1.5")),
    "lithophane_minutes_a": ("precise", Decimal("-1000"), Decimal("1000")),
    "lithophane_minutes_b": ("precise", Decimal("-100"), Decimal("100")),
    "lithophane_minutes_c": ("precise", Decimal("-10"), Decimal("10")),
    "lithophane_minutes_d": ("precise", Decimal("-10"), Decimal("10")),
    "lithophane_layer_mm": ("precise", Decimal("0.04"), Decimal("0.4")),
    "lithophane_cost_per_kg": ("decimal", Decimal("0"), Decimal("100000")),
    "store_pricing_printer": ("integer", 0, 1_000_000_000),
    "lithophane_turnaround_days": ("integer", 1, 90),
}
PRECISE_PLACES = Decimal("0.000001")  # "precise" settings (fitted coefficients) keep 6 decimal places


def parse_setting(key: str, raw) -> str:
    """The value to store for `key`, normalised (decimals to 2 places, "precise" ones to 6), or ValueError
    with the reason."""
    if key not in SETTING_RULES:
        raise ValueError("Unknown setting.")
    kind, low, high = SETTING_RULES[key]
    if isinstance(raw, bool) or raw is None or str(raw).strip() == "":
        raise ValueError("A number is required.")
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        raise ValueError("A number is required.")
    if not value.is_finite() or abs(value.adjusted()) > 12:  # "1e999999999" must not build a huge number
        raise ValueError("A number of a sensible size is required.")
    if not Decimal(low) <= value <= Decimal(high):  # range first, still as a Decimal
        raise ValueError(f"Must be between {low} and {high}.")
    if kind == "integer":
        if value != value.to_integral_value():
            raise ValueError("A whole number is required.")
        return str(int(value))
    if kind == "precise":
        value = value.quantize(PRECISE_PLACES, rounding=ROUND_HALF_UP)
        return str(value.copy_abs() if value == 0 else value)
    return str((value + 0).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP).copy_abs() if value == 0
               else value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def all_settings() -> dict:
    rows = {row.key: row for row in Setting.objects.select_related("updated_by").filter(key__in=DEFAULTS)}
    result = {}
    for key, default in DEFAULTS.items():
        row = rows.get(key)
        kind, low, high = SETTING_RULES[key]
        result[key] = {
            "value": row.value if row else default,
            "default": default,
            "kind": kind, "min": str(low), "max": str(high),
            "updated_at": row.updated_at if row else None,
            "updated_by": row.updated_by.username if row and row.updated_by else None,
        }
    return result


@transaction.atomic
def update_settings(*, actor, changes: dict) -> dict:
    """Check every value first (400 listing each bad key, nothing saved), then store and audit each change.
    Nothing is recomputed: batches and orders keep their own snapshots."""
    if not isinstance(changes, dict) or not changes:
        raise DomainError("validation_error", "Send one or more settings to change",
                          {"non_field_errors": ["Expected an object of key: value."]}, status_code=400)
    parsed, errors = {}, {}
    for key, raw in changes.items():
        try:
            parsed[key] = parse_setting(key, raw)
        except ValueError as exc:
            errors[key] = [str(exc)]
    if errors:
        raise DomainError("validation_error", "Some settings are not valid", errors, status_code=400)
    for key in sorted(parsed):  # one lock order for every request, so two PATCHes cannot deadlock
        value = parsed[key]
        current = Setting.objects.filter(key=key).values_list("value", flat=True).first()
        if current is None and value == parse_setting(key, DEFAULTS[key]):
            continue  # same as the default: nothing to store
        # get_or_create is safe when two requests create the same key at once (unique key)
        row, _ = Setting.objects.get_or_create(key=key, defaults={"value": DEFAULTS[key]})
        row = Setting.objects.select_for_update().get(pk=row.pk)
        if row.value == value:
            continue
        before = row.value
        row.value, row.updated_by = value, actor if getattr(actor, "pk", None) else None
        row.save()
        audit.log(actor, "update", "core_setting", key, {"value": before}, {"value": value})
    return all_settings()
