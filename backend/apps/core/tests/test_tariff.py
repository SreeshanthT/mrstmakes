"""Time-of-day electricity tariff (docs/05 "Cost snapshot")."""
import datetime
import importlib
from decimal import Decimal
from zoneinfo import ZoneInfo

from django.apps import apps as django_apps
from django.test import TestCase

from apps.core import tariff as T
from apps.core.exceptions import DomainError
from apps.core.models import AuditLog, ElectricityTariff, Setting
from apps.core.tests.factories import make_user

IST = ZoneInfo("Asia/Kolkata")
t = datetime.time
KSEB = [(t(6), t(18), "6.00"), (t(18), t(22), "9.00"), (t(22), t(6), "4.00")]


def ist(day, hour, minute=0):
    return datetime.datetime(2026, 11, day, hour, minute, tzinfo=IST)


class SlotRuleTests(TestCase):
    def test_kseb_and_whole_day_are_valid(self):
        T.validate_slots(KSEB)
        T.validate_slots([(t(0), t(0), "8")])
        T.validate_slots([(t(5, 30), t(5, 30), "8")])  # one slot, start = end: the whole day
        T.validate_slots([(t(0), t(18), "6"), (t(18), t(0), "9")])  # a slot may end at midnight
        T.validate_slots([(t(0), t(0), 8)])  # a whole number is fine

    def test_bad_slots_are_refused(self):
        cases = {
            "gap": [(t(6), t(18), "6"), (t(19), t(6), "4")],
            "overlap": [(t(6), t(18), "6"), (t(17), t(6), "4")],
            "short of midnight": [(t(0), t(23), "6")],
            "zero length among others": [(t(6), t(6), "6"), (t(6), t(18), "6"), (t(18), t(6), "4")],
            "seconds": [(t(6, 0, 30), t(6, 0, 30), "6")],
            "negative": [(t(0), t(0), "-1")],
            "not a number": [(t(0), t(0), "abc")],
            "nan": [(t(0), t(0), "NaN")],
            "infinity": [(t(0), t(0), "Infinity")],
            "too big": [(t(0), t(0), "123456789")],
            "three decimals": [(t(0), t(0), "6.005")],
            "float": [(t(0), t(0), 6.1)],
            "none": [(t(0), t(0), None)],
            "empty": [],
        }
        for name, slots in cases.items():
            with self.subTest(name), self.assertRaises(DomainError) as err:
                T.validate_slots(slots)
            self.assertEqual((err.exception.code, err.exception.status_code), ("invalid_tariff", 400))


class SplitTests(TestCase):
    snapshot = T.flat_snapshot("0")

    def setUp(self):
        self.actor = make_user("boss", "Owner")
        self.kseb = T.create_tariff(actor=self.actor, effective_from=datetime.date(2098, 1, 1), slots=KSEB,
                                    note="KSEB ToD")
        self.snapshot = T.tariff_snapshot(self.kseb)

    def split(self, start, end):
        return {str(rate): hours.quantize(Decimal("0.01")) for rate, hours in T.electricity_split(start, end, self.snapshot)}

    def test_evening_run_splits_normal_and_peak(self):
        self.assertEqual(self.split(ist(10, 17), ist(10, 19, 30)), {"6.00": Decimal("1.00"), "9.00": Decimal("1.50")})
        # 100 W: 0.1 kWh an hour -> 1 h x 6 + 1.5 h x 9 = 19.5 rupees per kW, 1.95 at 100 W
        self.assertEqual(T.electricity_cost(ist(10, 17), ist(10, 19, 30), 100, self.snapshot), Decimal("1.95"))

    def test_overnight_run_crosses_midnight(self):
        self.assertEqual(self.split(ist(10, 21), ist(11, 7)),
                         {"4.00": Decimal("8.00"), "6.00": Decimal("1.00"), "9.00": Decimal("1.00")})

    def test_utc_times_are_split_in_ist(self):
        start = ist(10, 17).astimezone(datetime.timezone.utc)
        self.assertEqual(self.split(start, start + datetime.timedelta(hours=2)),
                         {"6.00": Decimal("1.00"), "9.00": Decimal("1.00")})

    def test_odd_seconds_and_a_long_run(self):
        start = ist(10, 17, 59) + datetime.timedelta(seconds=30)
        split = self.split(start, start + datetime.timedelta(minutes=1))
        self.assertEqual(sum(split.values()), Decimal("0.02"))
        week = self.split(ist(1, 0), ist(8, 0))
        self.assertEqual(week, {"4.00": Decimal("56.00"), "6.00": Decimal("84.00"), "9.00": Decimal("28.00")})

    def test_boundaries_and_slots_ending_at_midnight(self):
        self.assertEqual(self.split(ist(10, 18), ist(10, 19)), {"9.00": Decimal("1.00")})  # starts on a boundary
        snap = T.tariff_snapshot(T.create_tariff(actor=self.actor, effective_from=datetime.date(2099, 1, 1),
                                                 slots=[(t(0), t(18), "6"), (t(18), t(0), "9")]))
        split = {str(r): h for r, h in T.electricity_split(ist(10, 17), ist(11, 1), snap)}
        self.assertEqual(split, {"6.00": Decimal(2), "9.00": Decimal(6)})

    def test_whole_day_slot_starting_off_midnight(self):
        snap = T.tariff_snapshot(T.create_tariff(actor=self.actor, effective_from=datetime.date(2099, 1, 1),
                                                 slots=[(t(5, 30), t(5, 30), "8")]))
        self.assertEqual(T.electricity_split(ist(10, 4), ist(10, 7), snap), [(Decimal("8.00"), Decimal(3))])

    def test_hours_are_exact(self):
        start = ist(10, 17) + datetime.timedelta(microseconds=123457)
        total = sum(h for _, h in T.electricity_split(start, start + datetime.timedelta(hours=1), self.snapshot))
        self.assertEqual(total, Decimal(1))
        ten_years = T.electricity_split(ist(1, 0), ist(1, 0) + datetime.timedelta(days=3650), self.snapshot)
        self.assertEqual(dict(ten_years)[Decimal("6.00")], Decimal(43800))

    def test_a_snapshot_that_misses_hours_is_an_error(self):
        broken = {"slots": [{"start": "06:00", "end": "18:00", "rate_per_kwh": "6"}]}
        with self.assertRaises(ValueError):
            T.electricity_split(ist(10, 5), ist(10, 7), broken)

    def test_no_time_or_no_snapshot_costs_nothing(self):
        self.assertEqual(T.electricity_cost(ist(10, 5), ist(10, 5), 100, self.snapshot), 0)
        self.assertEqual(T.electricity_cost(ist(10, 5), ist(10, 6), 100, {}), 0)

    def test_flat_snapshot_matches_the_old_formula(self):
        # 2 h x 100 W x 8.00 = 1.60, as the batch cost did before time-of-day tariffs
        self.assertEqual(T.electricity_cost(ist(10, 5), ist(10, 7), 100, T.flat_snapshot("8.00")), Decimal("1.60"))


class TariffInForceTests(TestCase):
    def setUp(self):
        self.actor = make_user("boss", "Owner")

    def test_seed_is_in_force_until_a_new_tariff(self):
        seed = T.tariff_at(ist(10, 12))
        self.assertEqual(seed.effective_from, datetime.date(2000, 1, 1))
        new = T.create_tariff(actor=self.actor, effective_from=datetime.date(2099, 11, 15), slots=KSEB)
        self.assertEqual(T.tariff_at(datetime.datetime(2099, 11, 14, 23, 59, tzinfo=IST)), seed)
        midnight = datetime.datetime(2099, 11, 15, 0, 0, tzinfo=IST)
        self.assertEqual(T.tariff_at(midnight), new)  # the IST day, not the UTC one
        self.assertEqual(T.tariff_at(midnight.astimezone(datetime.timezone.utc)), new)

    def test_a_tariff_starts_tomorrow_or_later(self):
        from django.utils import timezone

        today = timezone.now().astimezone(IST).date()
        for day in (today, today - datetime.timedelta(days=9)):
            with self.subTest(day), self.assertRaises(DomainError) as err:
                T.create_tariff(actor=self.actor, effective_from=day, slots=KSEB)
            self.assertEqual(err.exception.code, "tariff_in_past")
        T.create_tariff(actor=self.actor, effective_from=today + datetime.timedelta(days=1), slots=KSEB)

    def test_create_is_audited_and_a_day_has_one_tariff(self):
        T.create_tariff(actor=self.actor, effective_from=datetime.date(2099, 12, 1), slots=KSEB, note="ToD")
        row = AuditLog.objects.get(table_name="core_electricitytariff")
        self.assertEqual(row.after_json["slots"][1], {"start": "18:00", "end": "22:00", "rate_per_kwh": "9.00"})
        with self.assertRaises(DomainError) as err:
            T.create_tariff(actor=self.actor, effective_from=datetime.date(2099, 12, 1), slots=KSEB)
        self.assertEqual(err.exception.code, "tariff_exists")

    def test_bad_slots_create_nothing(self):
        with self.assertRaises(DomainError):
            T.create_tariff(actor=self.actor, effective_from=datetime.date(2099, 12, 1), slots=KSEB[:2])
        self.assertEqual(ElectricityTariff.objects.count(), 1)  # only the seed


class SeedMigrationTests(TestCase):
    def test_seed_copies_the_flat_rate(self):
        migration = importlib.import_module("apps.core.migrations.0006_seed_tariff")
        ElectricityTariff.objects.all().delete()
        Setting.objects.create(key="electricity_rate_per_kwh", value="7.25")
        migration.forwards(django_apps, None)
        seed = ElectricityTariff.objects.get()
        slot = seed.slots.get()
        self.assertEqual((seed.effective_from, slot.start_time, slot.end_time, slot.rate_per_kwh),
                         (datetime.date(2000, 1, 1), t(0), t(0), Decimal("7.25")))
        migration.forwards(django_apps, None)  # runs once
        self.assertEqual(ElectricityTariff.objects.count(), 1)

    def test_seed_survives_a_broken_stored_rate(self):
        migration = importlib.import_module("apps.core.migrations.0006_seed_tariff")
        ElectricityTariff.objects.all().delete()
        Setting.objects.create(key="electricity_rate_per_kwh", value="oops")
        migration.forwards(django_apps, None)
        self.assertEqual(ElectricityTariff.objects.get().slots.get().rate_per_kwh, Decimal("8.00"))

    def test_seed_without_a_stored_rate_uses_the_default(self):
        self.assertEqual(ElectricityTariff.objects.get().slots.get().rate_per_kwh, Decimal("8.00"))


class TariffApiTests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient

        self.client = APIClient()
        self.owner = make_user("boss", "Owner")
        self.maker = make_user("maker", "Production")
        self.url = "/api/v1/settings/tariffs/"
        self.body = {"effective_from": "2099-01-01", "note": "KSEB ToD", "slots": [
            {"start": "06:00", "end": "18:00", "rate_per_kwh": "6.00"},
            {"start": "18:00", "end": "22:00", "rate_per_kwh": "9.00"},
            {"start": "22:00", "end": "06:00", "rate_per_kwh": "4.00"}]}

    def test_owner_lists_and_adds_tariffs(self):
        self.client.force_authenticate(self.owner)
        rows = self.client.get(self.url).data
        self.assertEqual([(r["effective_from"], r["in_force"]) for r in rows], [("2000-01-01", True)])
        res = self.client.post(self.url, self.body, format="json")
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["slots"][1], res.data["in_force"]),
                         ({"start": "18:00", "end": "22:00", "rate_per_kwh": "9.00"}, False))
        rows = self.client.get(self.url).data
        self.assertEqual([r["effective_from"] for r in rows], ["2099-01-01", "2000-01-01"])
        self.assertEqual(self.client.get(f"{self.url}{res.data['id']}/").data["note"], "KSEB ToD")
        self.assertEqual(self.client.get(f"{self.url}999999/").status_code, 404)

    def test_bad_tariffs_are_400_in_the_shared_shape(self):
        self.client.force_authenticate(self.owner)
        cases = [
            ({**self.body, "slots": self.body["slots"][:2]}, "invalid_tariff"),
            ({**self.body, "effective_from": "2001-01-01"}, "tariff_in_past"),
            ({**self.body, "slots": [{"start": "6am", "end": "18:00", "rate_per_kwh": "6"}]}, "validation_error"),
            ({**self.body, "slots": [{"start": "00:00", "end": "00:00", "rate_per_kwh": "x"}]}, "invalid_tariff"),
        ]
        for body, code in cases:
            with self.subTest(code=code):
                res = self.client.post(self.url, body, format="json")
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, code))
        self.client.post(self.url, self.body, format="json")
        res = self.client.post(self.url, self.body, format="json")
        self.assertEqual(res.data["error"]["code"], "tariff_exists")

    def test_a_tariff_is_never_changed(self):
        self.client.force_authenticate(self.owner)
        seed = self.client.get(self.url).data[0]["id"]
        self.assertEqual(self.client.patch(f"{self.url}{seed}/", {}, format="json").status_code, 405)
        self.assertEqual(self.client.delete(f"{self.url}{seed}/").status_code, 405)
        self.assertEqual(self.client.put(self.url, {}, format="json").status_code, 405)

    def test_the_seed_follows_a_rate_set_after_it(self):
        migration = importlib.import_module("apps.core.migrations.0007_seed_tariff_follows_setting")
        Setting.objects.create(key="electricity_rate_per_kwh", value="9.00")
        migration.forwards(django_apps, None)
        self.assertEqual(ElectricityTariff.objects.get().slots.get().rate_per_kwh, Decimal("9.00"))

    def test_production_manager_may_not_read_or_add(self):
        self.client.force_authenticate(self.maker)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, self.body, format="json").status_code, 403)
        self.assertEqual(self.client.put(self.url, self.body, format="json").status_code, 403)
