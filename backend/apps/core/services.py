import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction

from . import audit
from .exceptions import DomainError
from .models import Setting

DEFAULTS = {
    "profit_pct": "30",
    "min_profit_per_unit": "100.00",  # profit is at least this per unit, whatever profit_pct gives; 0 = off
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
    "design_print_days": "7",  # a ready-made design out of stock: printed to order, ships within this many days (#361)
    # Honeycomb instant estimate (docs/honeycomb.md "Instant estimate"; fitted in slicer/README.md, #243)
    "honeycomb_grams_lattice": "1.270459",  # grams per cm3 of lattice (area x 2.5 mm)
    "honeycomb_grams_frame": "0.971115",  # fitted for the whole frame ring, per cm3 of (frame area x 3.5 mm)
    "honeycomb_minutes_a": "6.047845",
    "honeycomb_minutes_b": "1.035711",  # minutes per gram
    "honeycomb_minutes_c": "0.013887",  # minutes per mm of wall
    # line art (#309): the AMS changes colour in the front layers; time and purged filament per piece
    "honeycomb_ams_minutes": "20",
    "honeycomb_ams_purge_g": "15",
    # Store payments (docs/04 "Web order"): offline = collected outside the app (WhatsApp/Instagram)
    "store_payment_mode": "offline",
    "store_contact_whatsapp": "",  # digits with the country code, e.g. 919876543210
    "store_contact_instagram": "",  # handle without the @
    "store_offline_unpaid_days": "7",  # an offline order unpaid this long is cancelled; 0 = never
    # made-to-order units go into print batches by themselves (auto) or only by hand (manual) (#373)
    "production_batch_mode": "auto",
    # what the store makes from a customer's photo (#385): on sale, or researching (tested by staff, not sold)
    "store_line_status": "on_sale",
    "store_honeycomb_status": "researching",
    "store_duo_status": "researching",
    "store_lithophane_status": "researching",
}

PAYMENT_MODES = ("offline", "razorpay")
BATCH_MODES = ("auto", "manual")
PHOTO_STATUSES = ("on_sale", "researching")
PHOTO_PRODUCTS = ("line", "honeycomb", "duo", "lithophane")  # in store order; setting store_<name>_status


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
    "min_profit_per_unit": ("decimal", Decimal("0"), Decimal("100000")),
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
    "design_print_days": ("integer", 1, 90),
    "honeycomb_grams_lattice": ("precise", Decimal("0.1"), Decimal("3")),
    "honeycomb_grams_frame": ("precise", Decimal("0.1"), Decimal("3")),
    "honeycomb_minutes_a": ("precise", Decimal("-1000"), Decimal("1000")),
    "honeycomb_minutes_b": ("precise", Decimal("-100"), Decimal("100")),
    "honeycomb_minutes_c": ("precise", Decimal("-10"), Decimal("10")),
    "honeycomb_ams_minutes": ("precise", Decimal("0"), Decimal("600")),
    "honeycomb_ams_purge_g": ("precise", Decimal("0"), Decimal("500")),
    # ("choice", choices, None) and ("text", pattern, max length) are the non-numeric kinds
    "store_payment_mode": ("choice", PAYMENT_MODES, None),
    "store_contact_whatsapp": ("text", r"[0-9]{10,15}", 15),
    "store_contact_instagram": ("text", r"[A-Za-z0-9._]{1,30}", 30),
    "store_offline_unpaid_days": ("integer", 0, 90),
    "production_batch_mode": ("choice", BATCH_MODES, None),
    **{f"store_{name}_status": ("choice", PHOTO_STATUSES, None) for name in PHOTO_PRODUCTS},
}
NUMBER_KINDS = ("decimal", "integer", "precise")
TEXT_HINTS = {"store_contact_whatsapp": "digits only, 10 to 15, with the country code",
              "store_contact_instagram": "letters, digits, dots and underscores, without the @"}
PRECISE_PLACES = Decimal("0.000001")  # "precise" settings (fitted coefficients) keep 6 decimal places


def parse_setting(key: str, raw) -> str:
    """The value to store for `key`, normalised (decimals to 2 places, "precise" ones to 6), or ValueError
    with the reason."""
    if key not in SETTING_RULES:
        raise ValueError("Unknown setting.")
    kind, low, high = SETTING_RULES[key]
    if kind == "choice":
        if not isinstance(raw, str) or raw.strip() not in low:
            raise ValueError(f"Must be one of: {', '.join(low)}.")
        return raw.strip()
    if kind == "text":
        if raw is None:
            raw = ""
        if not isinstance(raw, str):
            raise ValueError("Text is required.")
        value = raw.strip()
        if value and not re.fullmatch(low, value):
            raise ValueError(f"Use {TEXT_HINTS.get(key, 'a valid value')}, or leave it empty.")
        return value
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
        if kind == "choice":
            limits = {"choices": list(low)}
        elif kind == "text":
            limits = {"max_length": high, "format": TEXT_HINTS.get(key, "")}
        else:
            limits = {"min": str(low), "max": str(high)}
        result[key] = {
            "value": row.value if row else default,
            "default": default,
            "kind": kind, **limits,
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
    if parsed.get("store_payment_mode") == "razorpay":
        from apps.sales.payments import gateway_ready

        problem = gateway_ready()
        if problem:
            errors["store_payment_mode"] = [f"Razorpay is not configured: {problem}"]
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


def photo_product_on_sale(name: str) -> bool:
    """Whether the store sells this product from a customer's photo now (#385). A bad stored value is not on sale."""
    return get_setting(f"store_{name}_status") == "on_sale"


def photo_products_on_sale() -> list[str]:
    return [name for name in PHOTO_PRODUCTS if photo_product_on_sale(name)]


def require_photo_product(*names: str) -> None:
    """409 not_on_sale unless at least one of these photo products is on sale. Only a customer's new photo piece is
    refused: ready-made designs, placed orders and staff test slices do not ask."""
    if not any(photo_product_on_sale(name) for name in names):
        raise DomainError("not_on_sale", "This is not available right now.", {"products": list(names)})


def store_payment_mode() -> str:
    """How website orders are paid now: "offline" (collected outside the app) or "razorpay". A bad stored
    value, or "razorpay" while the server's gateway can no longer take payments (keys removed after the
    switch), falls back to offline, so checkout never offers a payment it cannot take."""
    import logging

    from apps.sales.payments import gateway_ready

    value = get_setting("store_payment_mode")
    if value not in PAYMENT_MODES:
        return "offline"
    if value == "razorpay":
        problem = gateway_ready()
        if problem:
            logging.getLogger("apps.core.alerts").error(
                "Owner alert: store_payment_mode is razorpay but %s; the store takes orders offline", problem)
            return "offline"
    return value


def store_contact() -> dict:
    """Where customers arrange an offline payment: {"whatsapp", "instagram"}, each possibly empty."""
    return {"whatsapp": get_setting("store_contact_whatsapp") or "",
            "instagram": get_setting("store_contact_instagram") or ""}


def store_payment_options() -> dict:
    """What the store shows about paying (GET /store/payment/)."""
    return {"mode": store_payment_mode(), **store_contact()}
