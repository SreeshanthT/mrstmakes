"""The first electricity tariff: one whole-day slot at the flat rate in use until now (the stored
`electricity_rate_per_kwh` setting, else its 8.00 default), effective from 2000-01-01 so it covers every
older batch and old costs do not move (docs/05)."""
import datetime
from decimal import Decimal, InvalidOperation

from django.db import migrations

SEED_FROM = datetime.date(2000, 1, 1)


def forwards(apps, schema_editor):
    Tariff = apps.get_model("core", "ElectricityTariff")
    if Tariff.objects.exists():
        return
    row = apps.get_model("core", "Setting").objects.filter(key="electricity_rate_per_kwh").first()
    try:
        rate = Decimal(row.value).quantize(Decimal("0.01")) if row is not None else Decimal("8.00")
    except InvalidOperation:  # a value written outside the settings screen
        rate = Decimal("8.00")
    if not rate.is_finite() or rate < 0:
        rate = Decimal("8.00")
    tariff = Tariff.objects.create(effective_from=SEED_FROM, note="Flat rate before time-of-day tariffs")
    midnight = datetime.time(0, 0)
    apps.get_model("core", "TariffSlot").objects.create(tariff=tariff, start_time=midnight, end_time=midnight,
                                                        rate_per_kwh=rate)


def backwards(apps, schema_editor):
    apps.get_model("core", "ElectricityTariff").objects.filter(effective_from=SEED_FROM).delete()


class Migration(migrations.Migration):
    dependencies = [("core", "0005_electricity_tariff")]

    operations = [migrations.RunPython(forwards, backwards)]
