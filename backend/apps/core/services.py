from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction

from . import audit
from .exceptions import DomainError
from .models import Setting

DEFAULTS = {
    "electricity_rate_per_kwh": "8.00",
    "profit_pct": "30",
    "packing_cost": "10.00",
    "own_time_per_unit": "0.00",
    "wear_per_unit": "0.00",  # printer wear share per unit (nozzle, belts, plate)
    "shipping_cost_per_unit": "60.00",
    "price_ending": "9",  # suggested prices round up to a whole number ending in this digit
    "gst_on_fees_pct": "18",  # GST the channel charges on its commission
    "lithophane_return_window_days": "7",  # customer photos are deleted this long after delivery
    "channel_stock_buffer": "1",  # units held back from marketplace stock figures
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
    "electricity_rate_per_kwh": ("decimal", Decimal("0"), Decimal("1000")),
    "profit_pct": ("decimal", Decimal("0"), Decimal("1000")),
    "packing_cost": ("decimal", Decimal("0"), Decimal("100000")),
    "own_time_per_unit": ("decimal", Decimal("0"), Decimal("100000")),
    "wear_per_unit": ("decimal", Decimal("0"), Decimal("100000")),
    "shipping_cost_per_unit": ("decimal", Decimal("0"), Decimal("100000")),
    "price_ending": ("integer", 0, 9),
    "gst_on_fees_pct": ("decimal", Decimal("0"), Decimal("100")),
    "lithophane_return_window_days": ("integer", 0, 365),
    "channel_stock_buffer": ("integer", 0, 1000),
}


def parse_setting(key: str, raw) -> str:
    """The value to store for `key`, normalised (decimals to 2 places), or ValueError with the reason."""
    if key not in SETTING_RULES:
        raise ValueError("Unknown setting.")
    kind, low, high = SETTING_RULES[key]
    if isinstance(raw, bool) or raw is None or str(raw).strip() == "":
        raise ValueError("A number is required.")
    try:
        value = Decimal(str(raw).strip())
    except InvalidOperation:
        raise ValueError("A number is required.")
    if not value.is_finite():
        raise ValueError("A number is required.")
    if kind == "integer":
        if value != value.to_integral_value():
            raise ValueError("A whole number is required.")
        value = int(value)
    if not low <= value <= high:
        raise ValueError(f"Must be between {low} and {high}.")
    return str(value) if kind == "integer" else str(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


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
    for key, value in parsed.items():
        row = Setting.objects.select_for_update().filter(key=key).first()
        before = row.value if row else DEFAULTS[key]
        if row is None:
            row = Setting(key=key)
        elif row.value == value:
            continue
        row.value, row.updated_by = value, actor if getattr(actor, "pk", None) else None
        row.save()
        audit.log(actor, "update", "core_setting", key, {"value": before}, {"value": value})
    return all_settings()
