"""GET /store/lithophane/options/: the sizes the store offers (docs/06; #160)."""
import io
from decimal import Decimal

from django.core.cache import cache
from PIL import Image
from rest_framework.test import APITestCase

from apps.catalog.tests.test_bom import add_kit
from apps.catalog import services as catalog
from apps.catalog.models import LithophaneSize, Product
from apps.core.models import Setting
from apps.core.tests.factories import make_printer
from apps.production import lithophane_geometry as geo
from apps.production.services import estimate_lithophane
from apps.sales import services as sales
from apps.sales.models import Channel
from apps.store import services

URL = "/api/v1/store/lithophane/options/"


def set_settings(values):
    for key, value in values.items():
        Setting.objects.update_or_create(key=key, defaults={"value": value})


class OptionsTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.product = Product.objects.create(sku="LITHO-A5", name="Lithophane", category="lithophane",
                                              tracking_level="unit")
        self.printer = make_printer("A1-05", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                                    resale_value=Decimal("6000"), life_hours=5000)
        Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE, "commission_pct": Decimal("2")})[0]
        set_settings({"store_pricing_printer": str(self.printer.pk), "lithophane_turnaround_days": "5"})
        self.a5 = catalog.create_size(actor=None, name="15 x 20 cm", width_mm=Decimal("150"),
                                      height_mm=Decimal("200"), product=self.product, addon_name="Wooden stand",
                                      sort_order=2)
        add_kit(self.a5, "150", name="Wooden stand")
        self.small = catalog.create_size(actor=None, name="10 x 10 cm", width_mm=Decimal("100"),
                                         height_mm=Decimal("100"), product=self.product, sort_order=1)
        self.old = catalog.create_size(actor=None, name="Old size", width_mm=Decimal("90"), height_mm=Decimal("90"),
                                       product=self.product, active=False)

    def test_active_sizes_in_store_order_without_a_token(self):
        res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual([s["name"] for s in res.data["sizes"]], ["10 x 10 cm", "15 x 20 cm"])
        self.assertEqual((res.data["turnaround_days"], res.data["currency"]), (5, "INR"))
        a5 = res.data["sizes"][1]
        self.assertEqual({k: a5[k] for k in ("id", "width_mm", "height_mm", "orientation", "min_thickness_mm",
                                             "max_thickness_mm", "border_mm", "addon_name")},
                         {"id": self.a5.pk, "width_mm": "150.0", "height_mm": "200.0", "orientation": "portrait",
                          "min_thickness_mm": "0.80", "max_thickness_mm": "3.00", "border_mm": "3.0",
                          "addon_name": "Wooden stand"})

    def test_from_price_is_the_quote_of_an_all_white_panel(self):
        a5 = self.client.get(URL).data["sizes"][1]
        self.assertRegex(a5["from_price"], r"^\d+\.\d\d$")
        params = services.geometry_params(self.a5)
        buf = io.BytesIO()
        Image.new("L", (10, 10), services.WHITE).save(buf, "PNG")
        stats = geo.stats(geo.heightmap(buf.getvalue(), params), params)
        e = estimate_lithophane(volume_mm3=stats["volume_mm3"], height_mm=200, detail_mm=stats["detail_mm"])
        expected = sales.quote_price(grams=e["grams"], minutes=e["minutes"], parts=self.a5)["suggested_price"]
        self.assertEqual(a5["from_price"], str(expected))
        small = self.client.get(URL).data["sizes"][0]
        self.assertLess(Decimal(small["from_price"]), Decimal(a5["from_price"]))

    def test_no_costs_or_product_ids(self):
        sizes = self.client.get(URL).data["sizes"]
        self.assertEqual(len({frozenset(s) for s in sizes}), 1)  # every size has the same fields
        fields = set(sizes[0])
        self.assertEqual(fields, {"id", "name", "width_mm", "height_mm", "orientation", "min_thickness_mm",
                                  "max_thickness_mm", "border_mm", "addon_name", "from_price"})

    def test_changes_show_at_once_despite_the_cache(self):
        first = self.client.get(URL).data
        catalog.update_size(actor=None, size_id=self.small.pk, active=False)
        self.assertEqual([s["name"] for s in self.client.get(URL).data["sizes"]], ["15 x 20 cm"])
        set_settings({"profit_pct": "80"})
        again = self.client.get(URL).data["sizes"][0]
        self.assertGreater(Decimal(again["from_price"]), Decimal(first["sizes"][1]["from_price"]))
        # a change to a bill of materials or to a component's cost too (#320)
        led = add_kit(self.a5, "300", name="LED strip")
        dearer = self.client.get(URL).data["sizes"][0]
        self.assertGreater(Decimal(dearer["from_price"]), Decimal(again["from_price"]))
        catalog.update_component(actor=None, component_id=led.pk, unit_cost=Decimal("0"))
        self.assertEqual(self.client.get(URL).data["sizes"][0]["from_price"], again["from_price"])

    def test_no_photo_costs_less_than_from_price(self):
        a5 = Decimal(self.client.get(URL).data["sizes"][1]["from_price"])
        params = services.geometry_params(self.a5)
        for luma in (0, 128, 230, 255):
            buf = io.BytesIO()
            Image.new("L", (10, 10), luma).save(buf, "PNG")
            stats = geo.stats(geo.heightmap(buf.getvalue(), params), params)
            e = estimate_lithophane(volume_mm3=stats["volume_mm3"], height_mm=200, detail_mm=stats["detail_mm"])
            price = sales.quote_price(grams=e["grams"], minutes=e["minutes"], parts=self.a5)
            self.assertGreaterEqual(price["suggested_price"], a5, luma)

    def test_store_channel_change_shows_at_once(self):
        self.assertIsNotNone(self.client.get(URL).data["sizes"][0]["from_price"])
        Channel.objects.get(code="website").save()  # touched
        channel = Channel.objects.get(code="website")
        channel.active = False
        channel.save()
        self.assertIsNone(self.client.get(URL).data["sizes"][0]["from_price"])

    def test_a_bad_turnaround_setting_shows_the_default(self):
        Setting.objects.filter(key="lithophane_turnaround_days").update(value="7.5")
        cache.clear()
        res = self.client.get(URL)
        self.assertEqual((res.status_code, res.data["turnaround_days"]), (200, 7))

    def test_one_size_that_cannot_be_priced_does_not_break_the_list(self):
        from unittest import mock

        with mock.patch.object(services, "geometry_params", side_effect=ValueError("odd size")):
            res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual([s["from_price"] for s in res.data["sizes"]], [None, None])

    def test_from_price_is_null_while_the_store_cannot_quote(self):
        set_settings({"store_pricing_printer": "0"})
        res = self.client.get(URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual([s["from_price"] for s in res.data["sizes"]], [None, None])

    def test_cached_between_calls(self):
        from unittest import mock

        with mock.patch.object(services, "_fingerprint", return_value="fixed"):  # no half-hour boundary mid-test
            self.client.get(URL)
            LithophaneSize.objects.filter(pk=self.small.pk).update(name="Renamed")  # bypasses updated_at
            self.assertEqual(self.client.get(URL).data["sizes"][0]["name"], "10 x 10 cm")
