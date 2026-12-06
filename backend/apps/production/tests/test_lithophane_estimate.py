"""Lithophane instant estimate and the store quote price (docs/05 "Lithophane estimate"; #156)."""
from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APITestCase

from apps.catalog.models import Printer
from apps.core.exceptions import DomainError
from apps.core.models import Setting
from apps.core.services import DEFAULTS, SETTING_RULES, parse_setting
from apps.core.tests.factories import make_printer, make_user
from apps.production import services
from apps.sales import services as sales
from apps.sales.models import Channel

COEFFICIENTS = {"lithophane_density": "1.24", "lithophane_flow_factor": "0.96", "lithophane_minutes_a": "-10",
                "lithophane_minutes_b": "2", "lithophane_minutes_c": "0.05", "lithophane_minutes_d": "0.01",
                "lithophane_layer_mm": "0.12"}


def set_settings(values: dict):
    for key, value in values.items():
        Setting.objects.update_or_create(key=key, defaults={"value": value})


class EstimateTests(TestCase):
    def setUp(self):
        set_settings(COEFFICIENTS)

    def test_known_geometry_gives_the_expected_estimate(self):
        e = services.estimate_lithophane(volume_mm3=30000, height_mm=150, detail_mm=7000)
        # 30 cm3 x 1.24 x 0.96 = 35.712 g; 150 / 0.12 = 1250 layers
        # -10 + 2 x 35.712 + 0.05 x 1250 + 0.01 x 7000 = 193.92 -> 194
        self.assertEqual(e, {"grams": Decimal("35.71"), "minutes": 194, "layers": 1250})

    def test_layers_round_up_and_minutes_never_drop_below_one(self):
        self.assertEqual(services.estimate_lithophane(volume_mm3=1, height_mm=0.13, detail_mm=0)["layers"], 2)
        self.assertEqual(services.estimate_lithophane(volume_mm3=0, height_mm=0, detail_mm=0)["minutes"], 1)

    def test_a_settings_change_changes_the_estimate(self):
        before = services.estimate_lithophane(volume_mm3=30000, height_mm=150, detail_mm=7000)
        set_settings({"lithophane_minutes_d": "0.02", "lithophane_flow_factor": "1.00"})
        after = services.estimate_lithophane(volume_mm3=30000, height_mm=150, detail_mm=7000)
        self.assertEqual(after["grams"], Decimal("37.20"))
        self.assertGreater(after["minutes"], before["minutes"] + 70)

    def test_bad_settings_and_inputs(self):
        Setting.objects.filter(key="lithophane_layer_mm").update(value="0")  # outside its rule, stored by hand
        with self.assertRaises(DomainError) as ctx:
            services.estimate_lithophane(volume_mm3=1, height_mm=1, detail_mm=1)
        self.assertEqual((ctx.exception.code, ctx.exception.fields["key"]), ("invalid_setting", "lithophane_layer_mm"))
        set_settings(COEFFICIENTS)
        for bad in ({"volume_mm3": -1}, {"height_mm": "NaN"}, {"detail_mm": "abc"}, {"volume_mm3": None},
                    {"volume_mm3": "1e40"}, {"height_mm": "1e999999"}, {"height_mm": 257}, {"detail_mm": "1e8"}):
            args = {"volume_mm3": 1, "height_mm": 1, "detail_mm": 1, **bad}
            with self.subTest(bad), self.assertRaises(DomainError) as ctx:
                services.estimate_lithophane(**args)
            self.assertEqual(ctx.exception.code, "validation_error")

    def test_defaults_are_valid_and_precise_settings_keep_six_places(self):
        for key in COEFFICIENTS:
            with self.subTest(key):
                self.assertEqual(SETTING_RULES[key][0], "precise")
                parse_setting(key, DEFAULTS[key])  # the shipped default passes its own rule
        self.assertEqual(parse_setting("lithophane_minutes_d", "0.0119437"), "0.011944")
        self.assertEqual(parse_setting("lithophane_minutes_a", "-9.1"), "-9.100000")
        with self.assertRaises(ValueError):
            parse_setting("lithophane_layer_mm", "0")


class QuotePriceTests(TestCase):
    def setUp(self):
        set_settings({"wear_per_unit": "0", "packing_cost": "10.00", "own_time_per_unit": "0",
                      "shipping_cost_per_unit": "50.00", "profit_pct": "30", "gst_on_fees_pct": "18",
                      "price_ending": "9", "lithophane_cost_per_kg": "900"})
        self.printer = make_printer("A1-07", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                                    resale_value=Decimal("6000"), life_hours=5000)
        self.channel = Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE, "commission_pct": Decimal("2")})[0]

    def test_prices_with_the_store_channel_and_the_pricing_printer(self):
        from apps.catalog import bom, services as catalog
        from apps.catalog.tests.test_bom import litho_size

        set_settings({"store_pricing_printer": str(self.printer.pk)})
        size = litho_size()
        led = catalog.create_component(actor=None, name="LED strip", unit="m", unit_cost=Decimal("50"))
        bom.add_line(actor=None, owner=size, component_id=led.pk, qty=Decimal("0.5"))
        # a printed frame of 50 g and 120 min costs like that print: 45.00 + 1.60 + 12.00
        bom.add_printed(actor=None, owner=size, name="Frame", source="typed", grams=Decimal("50"), minutes=120)
        p = sales.quote_price(grams=50, minutes=120, parts=size)
        same = sales.price_from_estimate(grams=50, minutes=120, printer=self.printer, cost_per_kg=Decimal("900"),
                                         channel=self.channel, frame_print=Decimal("58.60"), components=25)
        self.assertEqual(p["filament"], Decimal("45.00"))
        self.assertEqual((p["frame_print"], p["components"]), (Decimal("58.60"), Decimal("25.00")))
        self.assertEqual(p["suggested_price"], same["suggested_price"])
        bare = sales.quote_price(grams=50, minutes=120)
        self.assertEqual((bare["frame_print"], bare["components"]), (Decimal("0"), Decimal("0")))

    def test_store_not_configured(self):
        cases = [("0", None), ("999999", None), (None, "inactive printer"), (None, "no channel")]
        for printer_value, what in cases:
            with self.subTest(printer_value or what):
                set_settings({"store_pricing_printer": printer_value or str(self.printer.pk)})
                if what == "inactive printer":
                    Printer.objects.filter(pk=self.printer.pk).update(active=False)
                if what == "no channel":
                    Printer.objects.filter(pk=self.printer.pk).update(active=True)
                    Channel.objects.filter(code="website").update(active=False)
                with self.assertRaises(DomainError) as ctx:
                    sales.quote_price(grams=50, minutes=120)
                self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("store_not_configured", 409))


class SettingsApiTests(APITestCase):
    def test_new_settings_are_listed_with_their_rules(self):
        self.client.force_authenticate(make_user())
        data = self.client.get("/api/v1/settings/").data
        self.assertEqual((data["lithophane_minutes_a"]["kind"], data["lithophane_minutes_a"]["min"]),
                         ("precise", "-1000"))
        self.assertEqual((data["store_pricing_printer"]["kind"], data["store_pricing_printer"]["value"]),
                         ("integer", "0"))
        res = self.client.patch("/api/v1/settings/", {"lithophane_minutes_d": "0.0123456"}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(Setting.objects.get(key="lithophane_minutes_d").value, "0.012346")
