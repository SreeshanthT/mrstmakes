from decimal import Decimal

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
