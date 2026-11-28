"""Time-of-day electricity tariff (docs/05 "Cost snapshot"): which rate applies to each hour of a print.

A tariff is a set of slots in IST that cover the whole day. A run copies the tariff in force at its
start (`tariff_snapshot`), and its electricity cost is the run's hours split by those slots.
"""
from __future__ import annotations

import datetime
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import audit
from .exceptions import DomainError
from .models import ElectricityTariff, TariffSlot

DAY = 24 * 60  # minutes
MAX_RATE = Decimal("100000")


def _local_tz():
    return ZoneInfo(settings.TIME_ZONE)


def _minutes(t: datetime.time) -> int:
    return t.hour * 60 + t.minute


def _fmt(t: datetime.time) -> str:
    return f"{t:%H:%M}"


def _bad(message: str):
    return DomainError("invalid_tariff", message, {"slots": [message]}, status_code=400)


def parse_rate(rate) -> Decimal:
    """A rate in rupees per kWh: a finite number from 0 to 100000 with at most 2 decimals."""
    if rate is None or isinstance(rate, (bool, float)):
        raise _bad("A rate is a number with up to 2 decimals, given as text or a whole number.")
    try:
        value = Decimal(str(rate).strip())
    except InvalidOperation:
        raise _bad("A rate is a number with up to 2 decimals.") from None
    if not value.is_finite() or not Decimal(0) <= value <= MAX_RATE:
        raise _bad(f"A rate is from 0 to {MAX_RATE}.")
    if value != value.quantize(Decimal("0.01")):
        raise _bad("A rate has at most 2 decimals.")
    return value.quantize(Decimal("0.01"))


def validate_slots(slots) -> None:
    """`slots` is a list of (start_time, end_time, rate). They must cover all 24 hours once: no gap,
    no overlap, whole minutes only. A slot may cross midnight; one slot with start = end is the whole day."""
    if not slots:
        raise _bad("A tariff needs at least one slot.")
    pieces = []
    for start, end, rate in slots:
        if start.second or start.microsecond or end.second or end.microsecond:
            raise _bad("Slot times are whole minutes.")
        parse_rate(rate)
        s, e = _minutes(start), _minutes(end)
        if s == e:
            if len(slots) != 1:
                raise _bad(f"The slot {_fmt(start)} to {_fmt(end)} has no length.")
            return  # the whole day
        pieces += [(s, e)] if e > s else [(s, DAY), (0, e)]
    pieces.sort()
    at = 0
    for s, e in pieces:
        if s > at:
            raise _bad(f"No rate from {at // 60:02d}:{at % 60:02d} to {s // 60:02d}:{s % 60:02d}.")
        if s < at:
            raise _bad(f"Slots overlap at {s // 60:02d}:{s % 60:02d}.")
        at = e
    if at != DAY:
        raise _bad(f"No rate from {at // 60:02d}:{at % 60:02d} to 24:00.")


@transaction.atomic
def create_tariff(*, actor, effective_from: datetime.date, slots, note: str = "") -> ElectricityTariff:
    """A new tariff from `effective_from` (IST date), which must be a future day: a tariff in force
    is never changed, so prints already costed keep their rates. `slots`: (start, end, rate) tuples."""
    validate_slots(slots)
    tomorrow = timezone.now().astimezone(_local_tz()).date() + datetime.timedelta(days=1)
    if effective_from < tomorrow:
        raise DomainError("tariff_in_past", "A new tariff starts tomorrow or later.",
                          {"effective_from": [f"Choose {tomorrow} or a later day."]}, status_code=400)
    exists = DomainError("tariff_exists", f"A tariff from {effective_from} already exists.",
                         {"effective_from": ["Choose another day; a started tariff is never changed."]},
                         status_code=400)
    if ElectricityTariff.objects.filter(effective_from=effective_from).exists():
        raise exists
    try:
        with transaction.atomic():
            tariff = ElectricityTariff.objects.create(effective_from=effective_from, note=note)
    except IntegrityError:  # created by someone else at the same moment
        raise exists from None
    TariffSlot.objects.bulk_create(
        TariffSlot(tariff=tariff, start_time=s, end_time=e, rate_per_kwh=parse_rate(r)) for s, e, r in slots
    )
    audit.log(actor, "create", "core_electricitytariff", tariff.pk, None, tariff_snapshot(tariff))
    return tariff


def tariff_at(moment: datetime.datetime) -> ElectricityTariff | None:
    """The tariff in force on `moment`'s IST date: the latest one effective on or before it."""
    day = moment.astimezone(_local_tz()).date()
    return ElectricityTariff.objects.filter(effective_from__lte=day).order_by("-effective_from").first()


def tariff_snapshot(tariff: ElectricityTariff | None) -> dict:
    """What a run keeps of its tariff, so a later tariff never changes it."""
    if tariff is None:
        return {}
    return {
        "tariff_id": tariff.pk,
        "effective_from": tariff.effective_from.isoformat(),
        "slots": [{"start": _fmt(s.start_time), "end": _fmt(s.end_time), "rate_per_kwh": str(s.rate_per_kwh)}
                  for s in sorted(tariff.slots.all(), key=lambda s: s.start_time)],  # uses a prefetch
    }


def flat_snapshot(rate) -> dict:
    """A whole-day snapshot at one rate (batches costed before time-of-day tariffs)."""
    return {"tariff_id": None, "effective_from": None,
            "slots": [{"start": "00:00", "end": "00:00", "rate_per_kwh": str(Decimal(rate))}]}


def _rate_table(snapshot: dict) -> list[tuple[int, int, Decimal]]:
    """[(start minute, end minute, rate)] covering 0..1440, midnight-crossing slots split in two."""
    table = []
    for slot in snapshot.get("slots", []):
        s = _minutes(datetime.time.fromisoformat(slot["start"]))
        e = _minutes(datetime.time.fromisoformat(slot["end"]))
        rate = Decimal(slot["rate_per_kwh"])
        if s == e:
            return [(0, DAY, rate)]
        table += [(s, e, rate)] if e > s else [(s, DAY, rate), (0, e, rate)]
    return sorted(table)


def electricity_split(started_at: datetime.datetime, ended_at: datetime.datetime, snapshot: dict):
    """[(rate, hours)] for the run's time, walked in IST across slot boundaries and midnight. Hours of
    the same rate are added together. Empty when there is no snapshot or no time."""
    table = _rate_table(snapshot or {})
    if not table or ended_at <= started_at:
        return []
    tz = _local_tz()
    at, end = started_at.astimezone(tz), ended_at.astimezone(tz)
    hours: dict[Decimal, Decimal] = {}
    while at < end:
        minute = at.hour * 60 + at.minute + Decimal(at.second * 1_000_000 + at.microsecond) / 60_000_000
        for s, e, rate in table:
            if s <= minute < e:
                break
        else:  # cannot happen with a valid tariff
            raise ValueError("The tariff does not cover the whole day.")
        midnight = datetime.datetime.combine(at.date(), datetime.time(0, 0), tzinfo=tz)
        boundary = midnight + datetime.timedelta(minutes=e)
        step_end = min(end, boundary)
        micros = (step_end - at) // datetime.timedelta(microseconds=1)  # exact, no float
        hours[rate] = hours.get(rate, Decimal(0)) + Decimal(micros) / Decimal(3_600_000_000)
        at = step_end
    return sorted(hours.items(), key=lambda x: x[0])


def electricity_cost(started_at, ended_at, watts, snapshot: dict) -> Decimal:
    """Rupees (not rounded): watts / 1000 x the sum of hours x slot rate."""
    kwh_per_hour = Decimal(watts) / Decimal(1000)
    return sum((hours * rate * kwh_per_hour for rate, hours in electricity_split(started_at, ended_at, snapshot)),
               Decimal(0))
