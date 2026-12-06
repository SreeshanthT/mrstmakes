"""Honeycomb instant estimate and "from" prices (docs/06 "POST /store/honeycomb/estimate/"; #246)."""
from decimal import Decimal
from unittest import mock

from django.core.cache import cache
from rest_framework.test import APITestCase

from apps.catalog.tests.test_bom import add_kit
from apps.core.models import Setting
from apps.core.tests.factories import make_printer
from apps.honeycomb import engine, services
from apps.honeycomb.models import FrameSize
from apps.sales import services as sales
from apps.sales.models import Channel

URL = "/api/v1/store/honeycomb/estimate/"


class EstimateFixture(APITestCase):
    def setUp(self):
        # the desk-stand frames need their stand to be offered (#327): 0 g and 0 min keep the prices tested here
        FrameSize.objects.filter(style="honeycomb").update(stand_grams=0, stand_minutes=0)
        cache.clear()
        printer = make_printer("A1-03", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                               resale_value=Decimal("6000"), life_hours=5000)
        Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE,
                                                                   "commission_pct": Decimal("2")})
        Setting.objects.update_or_create(key="store_pricing_printer", defaults={"value": str(printer.pk)})
        self.medium = FrameSize.objects.get(name="Medium", shape="rect", style="honeycomb")
        spec = self.medium.spec("portrait")
        self.art = engine._area(spec["art_poly"])
        self.frame_mm2 = engine._area(spec["outer_poly"]) - self.art
        self.outline = engine._perimeter(spec["outer_poly"])

    def body(self, **over):
        return {"frame": self.medium.pk, "orient": "portrait", "lattice_mm2": "16000", "wall_mm": "20000", **over}

    def post(self, **over):
        return self.client.post(URL, self.body(**over), format="json")


class EstimateTests(EstimateFixture):
    def test_the_price_is_quote_price_of_the_fitted_formula_with_the_bill_of_materials(self):
        add_kit(self.medium, "150", name="Wall hook")
        res = self.post()
        self.assertEqual(res.status_code, 200, res.data)
        lattice_cm3 = Decimal("16000") * Decimal("2.5") / 1000
        frame_cm3 = Decimal(str(self.frame_mm2)) * Decimal("3.5") / 1000
        grams = (Decimal("1.270459") * lattice_cm3 + Decimal("0.971115") * frame_cm3).quantize(Decimal("0.01"))
        minutes = round(Decimal("6.047845") + Decimal("1.035711") * grams + Decimal("0.013887") * 20000)
        want = sales.quote_price(grams=grams, minutes=minutes, parts=self.medium)
        self.assertEqual(want["components"], Decimal("150.00"))
        want = want["suggested_price"]
        self.assertEqual(res.data, {"price": str(want), "eta_days": 7, "currency": "INR"})

    def test_black_and_white_is_not_sold_yet(self):
        # the engine builds it (#326); the store prices and offers it from #327
        res = self.post(style="duo")
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["style"]))

    def test_the_settings_drive_the_price(self):
        before = Decimal(self.post().data["price"])
        Setting.objects.update_or_create(key="honeycomb_minutes_c", defaults={"value": "0.050000"})
        self.assertGreater(Decimal(self.post().data["price"]), before)

    def test_figures_that_do_not_fit_the_frame_are_refused(self):
        cases = {"lattice_mm2": [str(int(self.art * 0.05)), str(int(self.art * 1.2))],
                 "wall_mm": [str(int(self.outline / 2)), str(int(self.outline + 3 * self.art))]}
        for field, values in cases.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    res = self.post(**{field: value})
                    self.assertEqual((res.status_code, res.data["error"]["code"]), (400, "bad_estimate"))
                    self.assertEqual(set(res.data["error"]["fields"]), {field})

    def test_an_inactive_frame_or_an_orientation_it_does_not_offer_is_404(self):
        circle = FrameSize.objects.get(name="Medium", shape="circle", style="honeycomb")  # equal sides: portrait only
        self.assertEqual(self.post(frame=circle.pk, orient="landscape").status_code, 404)
        FrameSize.objects.filter(pk=self.medium.pk).update(active=False)
        self.assertEqual(self.post().status_code, 404)
        self.assertEqual(self.post(frame=999999).status_code, 404)

    def test_an_unpriceable_store_is_409(self):
        Setting.objects.filter(key="store_pricing_printer").delete()
        res = self.post()
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "store_not_configured"))

    def test_an_all_solid_picture_rounded_by_the_browser_is_accepted(self):
        self.assertEqual(self.post(lattice_mm2=str(int(self.art)), wall_mm=f"{self.outline - 0.05:.1f}").status_code,
                         200)

    def test_a_pair_no_photo_makes_is_never_priced_below_the_frames_floor(self):
        cheapest = Decimal(self.post(lattice_mm2=str(int(self.art * 0.11)), wall_mm=f"{self.outline:.1f}")
                           .data["price"])
        least = services.floor(self.medium, "portrait", Decimal(str(self.frame_mm2)))
        floor_price = sales.quote_price(grams=least["grams"], minutes=least["minutes"])["suggested_price"]
        self.assertGreaterEqual(cheapest, floor_price)

    def test_the_estimate_is_throttled(self):
        from rest_framework.throttling import ScopedRateThrottle

        with mock.patch.object(ScopedRateThrottle, "THROTTLE_RATES",
                               {**ScopedRateThrottle.THROTTLE_RATES, "store_estimate": "2/min"}):
            codes = [self.post().status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])


class FromPriceTests(EstimateFixture):
    def options(self):
        return {(f["name"], f["shape"]): f for f in self.client.get("/api/v1/store/honeycomb/options/").data["frames"]}

    def test_each_orientation_carries_every_field_the_store_preview_needs(self):
        # store/src/honeycomb/cells.ts `Spec`: a missing field blanked the store page once
        needed = {"art", "art_poly", "outer_poly", "origin", "outer", "panels", "split", "orient", "outer_mm"}
        for frame in self.options().values():
            for orientation in frame["orientations"]:
                with self.subTest(frame["name"], orient=orientation["orient"]):
                    self.assertLessEqual(needed, set(orientation))
                    spec = self.medium.spec(orientation["orient"]) if frame["name"] == "Medium" and                         frame["shape"] == "rect" else None
                    if spec:
                        self.assertEqual((list(orientation["art"]), list(orientation["outer"])),
                                         (list(spec["art"]), list(spec["outer"])))

    def test_every_frame_has_a_from_price_from_the_reference_portrait(self):
        frames = self.options()
        medium = frames["Medium", "rect"]
        stats = services._reference_stats(self.medium, "portrait")
        want = services.checked_estimate(self.medium, "portrait", lattice_mm2=Decimal(str(stats["lattice_mm2"])),
                                         wall_mm=Decimal(str(stats["wall_mm"])))["price"]
        landscape = services._reference_stats(self.medium, "landscape")
        other = services.checked_estimate(self.medium, "landscape", lattice_mm2=Decimal(str(landscape["lattice_mm2"])),
                                          wall_mm=Decimal(str(landscape["wall_mm"])))["price"]
        self.assertEqual(Decimal(medium["from_price"]), min(want, other))
        self.assertLess(Decimal(frames["Small", "rect"]["from_price"]), Decimal(frames["Large", "rect"]["from_price"]))

    def test_cached_and_moved_by_a_setting_or_a_frame_change(self):
        from apps.honeycomb import services as hc

        # the real fingerprint holds the half hour: fixed here, so a run across :00 or :30 cannot miss the cache
        fingerprint = {"value": "fixed-1"}
        with mock.patch("apps.store.services._fingerprint", side_effect=lambda: fingerprint["value"]):
            first = self.options()["Medium", "rect"]["from_price"]
            with mock.patch.object(services, "_reference_stats") as stats:
                self.assertEqual(self.options()["Medium", "rect"]["from_price"], first)  # from the cache
                stats.assert_not_called()
            Setting.objects.update_or_create(key="honeycomb_grams_lattice", defaults={"value": "2.000000"})
            fingerprint["value"] = "fixed-2"  # a setting changed: so does the real fingerprint
            second = self.options()["Medium", "rect"]["from_price"]
            self.assertGreater(Decimal(second), Decimal(first))
            add_kit(self.medium, "500", name="Wall hook")
            fingerprint["value"] = "fixed-3"  # a bill of materials changed: so does the real fingerprint (#320)
            self.assertGreater(Decimal(self.options()["Medium", "rect"]["from_price"]), Decimal(second))

    def test_no_pricing_printer_means_no_from_price_but_the_list_still_shows(self):
        Setting.objects.filter(key="store_pricing_printer").delete()
        frames = self.options()
        self.assertTrue(frames)
        self.assertTrue(all(f["from_price"] is None for f in frames.values()))
