from decimal import Decimal

from .models import Setting

DEFAULTS = {
    "electricity_rate_per_kwh": "8.00",
    "profit_pct": "30",
    "packing_cost": "10.00",
    "own_time_per_unit": "0.00",
}


def get_setting(key: str, default=None) -> str:
    row = Setting.objects.filter(key=key).first()
    if row is not None:
        return row.value
    return DEFAULTS.get(key, default)


def get_decimal(key: str) -> Decimal:
    return Decimal(str(get_setting(key, "0")))
