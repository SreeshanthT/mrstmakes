"""Price from an estimate: store quotes priced like runs and like suggest_price (docs/05; #155)."""
import datetime
from decimal import Decimal

from django.test import TestCase
from django.utils import timezone

from apps.core.exceptions import DomainError
from apps.core.models import ElectricityTariff, Setting
from apps.core.tests.factories import make_printer
from apps.sales import services
from apps.sales.models import Channel

SETTINGS = {"wear_per_unit": "1.00", "packing_cost": "10.00", "own_time_per_unit": "0",
            "shipping_cost_per_unit": "50.00", "profit_pct": "30", "gst_on_fees_pct": "18", "price_ending": "9",
            # these worked examples test the percentage; MinimumProfitTests test the floor
            "min_profit_per_unit": "0"}
PARTS = ("full_unit_cost", "shipping", "profit", "commission", "gst_on_commission", "rounding")


class PriceFromEstimateTests(TestCase):
    def setUp(self):
        for key, value in SETTINGS.items():
            Setting.objects.update_or_create(key=key, defaults={"value": value})
        # docs/05 printer: (30,000 + 6,000 - 6,000) / 5,000 h = 6.00 per hour
        self.printer = make_printer("A1-09", watts=100, purchase_cost=Decimal("30000"),
                                    parts_budget=Decimal("6000"), resale_value=Decimal("6000"), life_hours=5000)
        self.website = Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE, "commission_pct": Decimal("2")})[0]
        # a fixed moment on the seeded 8/kWh whole-day tariff
        self.at = timezone.make_aware(datetime.datetime(2026, 12, 1, 10, 0))

    def price(self, **kw):
        args = dict(grams=50, minutes=120, printer=self.printer, cost_per_kg=Decimal("900"), channel=self.website,
                    started_at=self.at)
        args.update(kw)
        return services.price_from_estimate(**args)

    def test_worked_example(self):
        p = self.price()
        self.assertEqual(p["filament"], Decimal("45.00"))  # 50 g x 900 / kg
        self.assertEqual(p["electricity"], Decimal("1.60"))  # 2 h x 100 W x 8 / kWh
        self.assertEqual(p["printer_wear"], Decimal("12.00"))  # 2 h x 6.00
        self.assertEqual((p["frame_print"], p["components"], p["wear"], p["packing"], p["own_time"]),
                         (Decimal("0.00"), Decimal("0.00"), Decimal("1.00"), Decimal("10.00"), Decimal("0.00")))
        self.assertEqual(p["full_unit_cost"], Decimal("69.60"))
        self.assertEqual(p["profit"], Decimal("35.88"))  # 30 % of 69.60 + 50 shipping
        # (119.60 + 35.88) / (1 - 0.02 x 1.18) = 159.24 -> 169; the 2 % fee is charged on 169
        self.assertEqual(p["suggested_price"], Decimal("169.00"))
        self.assertEqual((p["commission"], p["gst_on_commission"]), (Decimal("3.38"), Decimal("0.61")))
        self.assertEqual(p["store_gst"], Decimal("0.00"))
        self.assertEqual(p["rounding"], Decimal("9.53"))
        self.assertEqual(sum(p[k] for k in PARTS + ("store_gst",)), p["suggested_price"])

    def test_steps_add_up_and_the_bill_of_materials_counts(self):
        p = self.price(grams="123.45", minutes=377, frame_print="58.6", components="25")
        self.assertEqual((p["frame_print"], p["components"]), (Decimal("58.60"), Decimal("25.00")))
        self.assertEqual(p["full_unit_cost"], sum(p[k] for k in ("filament", "electricity", "printer_wear",
                                                                  "frame_print", "components", "wear", "packing",
                                                                  "own_time")))
        self.assertEqual(sum(p[k] for k in PARTS + ("store_gst",)), p["suggested_price"])
        self.assertEqual(p["suggested_price"] % 10, 9)

    def test_store_gst_is_included_in_the_price(self):
        Setting.objects.update_or_create(key="store_gst_pct", defaults={"value": "18"})
        p = self.price()
        # (119.60 + 35.88) / (1/1.18 - 0.0236) = 188.72 -> 189; GST is 189 - 189 / 1.18
        self.assertEqual(p["suggested_price"], Decimal("189.00"))
        self.assertEqual(p["store_gst"], Decimal("28.83"))
        self.assertEqual((p["commission"], p["gst_on_commission"]), (Decimal("3.78"), Decimal("0.68")))
        self.assertEqual(p["profit"], Decimal("35.88"))  # the profit is the same as without GST
        self.assertEqual(p["rounding"], Decimal("0.23"))
        self.assertEqual(sum(p[k] for k in PARTS + ("store_gst",)), p["suggested_price"])

    def test_tariff_slots_are_followed(self):
        from apps.core import tariff

        tomorrow = timezone.localdate() + datetime.timedelta(days=1)
        tariff.create_tariff(actor=None, effective_from=tomorrow,
                             slots=[(datetime.time(6), datetime.time(18), Decimal("5")),
                                    (datetime.time(18), datetime.time(6), Decimal("10"))])
        at = timezone.make_aware(datetime.datetime.combine(tomorrow, datetime.time(17, 0)))
        p = self.price(started_at=at)  # 1 h at 5 and 1 h at 10, 100 W
        self.assertEqual(p["electricity"], Decimal("1.50"))

    def test_no_tariff(self):
        ElectricityTariff.objects.all().delete()
        with self.assertRaises(DomainError) as ctx:
            self.price()
        self.assertEqual(ctx.exception.code, "no_tariff")

    def test_bad_settings(self):
        for key, value in (("price_ending", "12"), ("profit_pct", "-1"), ("store_gst_pct", "x")):
            with self.subTest(key):
                Setting.objects.update_or_create(key=key, defaults={"value": value})
                with self.assertRaises(DomainError) as ctx:
                    self.price()
                self.assertEqual((ctx.exception.code, ctx.exception.fields["key"]), ("invalid_setting", key))
                Setting.objects.filter(key=key).delete()
                for k, v in SETTINGS.items():
                    Setting.objects.update_or_create(key=k, defaults={"value": v})

    def test_fees_too_high(self):
        self.website.commission_pct = Decimal("90")
        with self.assertRaises(DomainError) as ctx:
            self.price()
        self.assertEqual(ctx.exception.code, "fees_too_high")
        # GST alone can push the fees over the price: 80 % x 1.18 = 94.4 % > 1 / 1.18 = 84.7 %
        self.website.commission_pct = Decimal("80")
        self.assertGreater(self.price()["suggested_price"], 0)
        Setting.objects.update_or_create(key="store_gst_pct", defaults={"value": "18"})
        with self.assertRaises(DomainError) as ctx:
            self.price()
        self.assertEqual(ctx.exception.code, "fees_too_high")

    def test_negative_inputs_are_refused(self):
        for kw in ({"grams": -1}, {"minutes": -5}, {"frame_print": "-2"}, {"components": "-1"}, {"grams": "abc"}, {"grams": "NaN"},
                   {"minutes": "Infinity"}, {"cost_per_kg": "-900"}, {"cost_per_kg": None}, {"grams": True},
                   {"minutes": "1e20"}):
            with self.subTest(kw), self.assertRaises(DomainError) as ctx:
                self.price(**kw)
            self.assertEqual((ctx.exception.code, list(ctx.exception.fields)), ("validation_error", list(kw)))

    def test_float_inputs_are_taken_as_written(self):
        self.assertEqual(self.price(cost_per_kg=900.1, grams=0.1)["filament"], Decimal("0.09"))

    def test_default_start_is_now(self):
        p = services.price_from_estimate(grams=50, minutes=120, printer=self.printer, cost_per_kg=Decimal("900"),
                                         channel=self.website)
        self.assertEqual(p["electricity"], Decimal("1.60"))


class MinimumProfitTests(TestCase):
    """Profit is the larger of profit_pct of the cost to cover and min_profit_per_unit (#316)."""

    setUp = PriceFromEstimateTests.setUp
    price = PriceFromEstimateTests.price

    def test_the_floor_lifts_a_small_profit(self):
        Setting.objects.update_or_create(key="min_profit_per_unit", defaults={"value": "100.00"})
        p = self.price()  # 30 % of 119.60 is 35.88
        self.assertEqual(p["profit"], Decimal("100.00"))
        # (119.60 + 100) / (1 - 0.02 x 1.18) = 224.91 -> 229
        self.assertEqual(p["suggested_price"], Decimal("229.00"))
        self.assertEqual(sum(p[k] for k in PARTS + ("store_gst",)), p["suggested_price"])

    def test_a_larger_percentage_wins(self):
        Setting.objects.update_or_create(key="min_profit_per_unit", defaults={"value": "100.00"})
        p = self.price(grams=1000, minutes=600)  # 1 kg over 10 h: 30 % of the cost to cover is far above 100
        self.assertGreater(p["profit"], Decimal("100.00"))
        self.assertEqual(p["profit"], services.money((p["full_unit_cost"] + p["shipping"]) * Decimal("0.30")))

    def test_zero_turns_it_off(self):
        self.assertEqual(self.price()["profit"], Decimal("35.88"))

    def test_the_default_is_100(self):
        Setting.objects.filter(key="min_profit_per_unit").delete()
        self.assertEqual(self.price()["profit"], Decimal("100.00"))

    def test_a_bad_value_is_refused(self):
        Setting.objects.update_or_create(key="min_profit_per_unit", defaults={"value": "-5"})
        with self.assertRaises(DomainError) as ctx:
            self.price()
        self.assertEqual((ctx.exception.code, ctx.exception.fields["key"]), ("invalid_setting", "min_profit_per_unit"))
