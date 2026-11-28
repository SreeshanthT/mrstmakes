"""The seed tariff (0006) copied the flat rate when it ran. A rate the Owner changed after that, before
the setting was retired, is moved into the seed's slot, so today's prints keep the rate last set."""
from decimal import Decimal, InvalidOperation

from django.db import migrations


def forwards(apps, schema_editor):
    row = apps.get_model("core", "Setting").objects.filter(key="electricity_rate_per_kwh").first()
    seed = apps.get_model("core", "ElectricityTariff").objects.filter(effective_from="2000-01-01").first()
    if row is None or seed is None:
        return
    try:
        rate = Decimal(row.value).quantize(Decimal("0.01"))
    except InvalidOperation:
        return
    if not rate.is_finite() or rate < 0:
        return
    slots = apps.get_model("core", "TariffSlot").objects.filter(tariff=seed)
    if slots.count() == 1:
        slots.update(rate_per_kwh=rate)


class Migration(migrations.Migration):
    dependencies = [("core", "0006_seed_tariff")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
