"""POST /store/lithophane/estimate/: the instant price from the browser's preview stats (docs/06; #161)."""
import io
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from PIL import Image
from rest_framework.test import APITestCase

from apps.catalog.tests.test_bom import add_kit
from apps.catalog import services as catalog
from apps.catalog.models import Product
from apps.core.models import Setting
from apps.core.tests.factories import make_printer, put_on_sale
from apps.production import lithophane_geometry as geo
from apps.production.services import estimate_lithophane
from apps.sales import services as sales
from apps.sales.models import Channel
from apps.store import services

URL = "/api/v1/store/lithophane/estimate/"


def photo_stats(size, luma_rows):
    """Stats of a real-looking panel: horizontal bands of the given lumas."""
    img = Image.new("L", (60, 80))
    band = 80 // len(luma_rows)
    for i, luma in enumerate(luma_rows):
        img.paste(luma, (0, i * band, 60, (i + 1) * band))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    params = services.geometry_params(size)
    return geo.stats(geo.heightmap(buf.getvalue(), params), params)


class EstimateTests(APITestCase):
    def setUp(self):
        put_on_sale()
        cache.clear()
        product = Product.objects.create(sku="LITHO-A5", name="Lithophane", category="lithophane",
                                         tracking_level="unit")
        printer = make_printer("A1-04", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                               resale_value=Decimal("6000"), life_hours=5000)
        Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE, "commission_pct": Decimal("2")})[0]
        for key, value in {"store_pricing_printer": str(printer.pk), "lithophane_turnaround_days": "6"}.items():
            Setting.objects.update_or_create(key=key, defaults={"value": value})
        self.size = catalog.create_size(actor=None, name="10 x 15 cm", width_mm=Decimal("100"),
                                        height_mm=Decimal("150"), product=product)
        add_kit(self.size, "100")
        self.stats = photo_stats(self.size, (30, 200, 90, 250))

    def body(self, **over):
        return {"size": self.size.pk, "volume_mm3": str(self.stats["volume_mm3"]),
                "detail_mm": str(self.stats["detail_mm"]), **over}

    def test_price_is_the_quote_for_these_stats_without_a_token(self):
        res = self.client.post(URL, self.body(), format="json")
        self.assertEqual(res.status_code, 200, res.data)
        e = estimate_lithophane(volume_mm3=self.stats["volume_mm3"], height_mm=150, detail_mm=self.stats["detail_mm"])
        expected = sales.quote_price(grams=e["grams"], minutes=e["minutes"], parts=self.size)["suggested_price"]
        self.assertEqual(res.data, {"price": str(expected), "eta_days": 6, "currency": "INR"})

    def test_impossible_figures_are_400_bad_estimate(self):
        floor = services.floor_stats(self.size)["volume_mm3"]
        cases = [
            ({"volume_mm3": str(round(floor * 0.9, 3))}, "volume_mm3"),  # below the all-white panel
            ({"volume_mm3": "45500"}, "volume_mm3"),  # above 100 x 150 x 3.0 = 45000 (+1 %)
            ({"detail_mm": "999999"}, "detail_mm"),
        ]
        for over, field in cases:
            with self.subTest(over):
                res = self.client.post(URL, self.body(**over), format="json")
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "bad_estimate"))
                self.assertEqual(list(res.data["error"]["fields"]), [field])
        # the floor itself (an all-white photo) and a slightly resampled one are fine
        for volume in (floor, floor * 0.995):
            res = self.client.post(URL, self.body(volume_mm3=str(round(volume, 3))), format="json")
            self.assertEqual(res.status_code, 200, res.data)

    def test_never_below_the_floor_price(self):
        floor = services.floor_stats(self.size)
        from_price = Decimal(self.client.get("/api/v1/store/lithophane/options/").data["sizes"][0]["from_price"])
        for volume, detail in ((floor["volume_mm3"], 0), (round(floor["volume_mm3"] * 0.995, 3), 0),
                               (floor["volume_mm3"], floor["detail_mm"])):
            with self.subTest(volume=volume, detail=detail):
                res = self.client.post(URL, self.body(volume_mm3=str(volume), detail_mm=str(detail)), format="json")
                self.assertEqual(res.status_code, 200, res.data)
                self.assertGreaterEqual(Decimal(res.data["price"]), from_price)
        # even with a time setting that makes detail lower the price
        Setting.objects.update_or_create(key="lithophane_minutes_d", defaults={"value": "-5"})
        res = self.client.post(URL, self.body(), format="json")
        self.assertGreaterEqual(Decimal(res.data["price"]), Decimal(services.price_for(
            self.size, volume_mm3=floor["volume_mm3"], detail_mm=floor["detail_mm"])))

    def test_raw_doubles_from_the_browser_are_accepted(self):
        res = self.client.post(URL, {"size": self.size.pk, "volume_mm3": self.stats["volume_mm3"] + 0.000000001,
                                     "detail_mm": 1234.567891234}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        res = self.client.post(URL, self.body(volume_mm3="1e40"), format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))

    def test_malformed_input_is_a_validation_error(self):
        for body in ({"size": self.size.pk}, self.body(volume_mm3="abc"), self.body(detail_mm="-1"),
                     self.body(size="x")):
            with self.subTest(body):
                res = self.client.post(URL, body, format="json")
                self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "validation_error"))

    def test_unknown_or_inactive_size_is_404(self):
        self.assertEqual(self.client.post(URL, self.body(size=999999), format="json").status_code, 404)
        catalog.update_size(actor=None, size_id=self.size.pk, active=False)
        self.assertEqual(self.client.post(URL, self.body(), format="json").status_code, 404)

    def test_store_not_configured_is_409(self):
        Setting.objects.filter(key="store_pricing_printer").update(value="0")
        res = self.client.post(URL, self.body(), format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "store_not_configured"))

    def test_the_estimate_throttle(self):
        from rest_framework.throttling import ScopedRateThrottle

        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES", {"store_estimate": "2/min"}):
            codes = [self.client.post(URL, self.body(), format="json").status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])
