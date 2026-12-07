"""Line art priced (#309): the white filament per frame, two-colour slicing with the AMS allowance, the instant
estimate from the strokes' area, and the "from" price. The engine builds for real; the slicer is mocked."""
from decimal import Decimal
from unittest import mock

from apps.core.models import Setting
from apps.honeycomb import engine, services
from apps.honeycomb.models import FrameSize, HoneycombQuote
from apps.honeycomb.tests.test_exact_price import SLICER, PriceFixture, answer
from apps.honeycomb.tests.test_quotes import BASE
from apps.production import profiles
from apps.production.models import SlicerProfile


def white_profile():
    return SlicerProfile.objects.get(name="Matte white PLA")


class LineFrames(PriceFixture):
    """Line art is its own product with its own frames (#327): self.small and self.large are the line-art copies
    (honeycomb migration 0014); the desk-stand honeycomb frames are hc_small and hc_large."""

    def setUp(self):
        super().setUp()
        self.hc_small, self.hc_large = self.small, self.large
        self.small = FrameSize.objects.get(name="Small", shape="rect", style="line")
        self.large = FrameSize.objects.get(name="Large", shape="rect", style="line")


class WhiteProfileTests(PriceFixture):
    def test_the_seeded_white_is_the_default_and_a_frame_can_have_its_own(self):
        self.assertEqual(profiles.resolve("honeycomb", self.small, colour="white")["filament"],
                         white_profile().current)
        self.assertEqual(profiles.resolve("honeycomb", self.small)["filament"].profile.name, "Matte black PLA")
        own = profiles.create_profile(actor=None, name="Silk white", kind="filament",
                                      base_preset="filament_pla_matte.json", overrides={})
        FrameSize.objects.filter(pk=self.small.pk).update(white_filament_profile=own)
        self.small.refresh_from_db()
        self.assertEqual(profiles.resolve("honeycomb", self.small, colour="white")["filament"], own.current)
        self.assertTrue(profiles.in_use(own))

    def test_the_frame_api_takes_only_an_active_filament_for_white(self):
        from apps.core.tests.factories import make_user

        self.client.force_authenticate(make_user())
        url = f"/api/v1/honeycomb/frame-sizes/{self.small.pk}/"
        process = SlicerProfile.objects.get(name="Honeycomb 0.20 mm")
        res = self.client.patch(url, {"white_filament_profile": process.pk}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("white_filament_profile", res.data["error"]["fields"])
        res = self.client.patch(url, {"white_filament_profile": white_profile().pk}, format="json")
        self.assertEqual((res.status_code, res.data["white_filament_profile"]), (200, white_profile().pk))


class LineEstimateTests(LineFrames):
    def estimate(self, **body):
        return self.client.post(f"{BASE}estimate/", {"frame": self.small.pk, "orient": "portrait", **body},
                                format="json")

    def test_more_strokes_cost_more_and_the_figures_must_fit(self):
        art = engine._area(self.small.spec("portrait")["art_poly"])
        few = self.estimate(style="line", black_mm2=0.05 * art)
        many = self.estimate(style="line", black_mm2=0.4 * art)
        self.assertEqual((few.status_code, many.status_code), (200, 200), (few.data, many.data))
        self.assertLess(Decimal(few.data["price"]), Decimal(many.data["price"]))
        self.assertEqual(self.estimate(style="line", black_mm2=art * 1.1).data["error"]["code"], "bad_estimate")
        # whole grid squares can pass a curved outline a little: up to a row of squares counts as the whole art
        full = self.estimate(style="line", black_mm2=art)
        over = self.estimate(style="line", black_mm2=art + 50)
        self.assertEqual((over.status_code, over.data["price"]), (200, full.data["price"]))
        res = self.estimate(style="line")
        self.assertEqual(res.status_code, 400)
        self.assertIn("black_mm2", res.data["error"]["fields"])
        # the honeycomb is another product with its own frames (#327): its body there is unchanged, and a line
        # frame refuses another style
        self.assertEqual(self.estimate(frame=self.hc_small.pk, **self.stats(self.hc_small)).status_code, 200)
        self.assertEqual(self.estimate().status_code, 400)
        res = self.estimate(style="honeycomb", **self.stats(self.small))
        self.assertEqual((res.status_code, list(res.data["error"]["fields"])), (400, ["style"]))

    def test_the_ams_allowance_is_in_the_estimate(self):
        black = Decimal(str(0.2 * engine._area(self.small.spec("portrait")["art_poly"])))
        base = services.line_estimate(self.small, "portrait", black_mm2=black, mesh=4.5)
        Setting.objects.update_or_create(key="honeycomb_ams_minutes", defaults={"value": "50"})
        Setting.objects.update_or_create(key="honeycomb_ams_purge_g", defaults={"value": "40"})
        more = services.line_estimate(self.small, "portrait", black_mm2=black, mesh=4.5)
        self.assertEqual((more["minutes"] - base["minutes"], more["grams"] - base["grams"]), (30, Decimal("25.00")))

    def test_options_give_a_line_art_from_price_and_the_line_numbers(self):
        data = self.client.get(f"{BASE}options/?style=line").data
        self.assertEqual(data["style"], "line")
        self.assertTrue(all(f["style"] == "line" for f in data["frames"]))
        small = next(f for f in data["frames"] if f["id"] == self.small.pk)
        honeycomb = next(f for f in self.client.get(f"{BASE}options/").data["frames"] if f["id"] == self.hc_small.pk)
        self.assertIsNotNone(small["from_price"])
        self.assertNotEqual(small["from_price"], honeycomb["from_price"])
        self.assertEqual((data["engine"]["line_step"], data["engine"]["styles"]), (engine.LINE_STEP,
                                                                                    ["honeycomb", "duo", "line"]))


class LineSettingRulesTests(LineFrames):
    def test_the_allowance_settings_are_checked(self):
        from apps.core.tests.factories import make_user

        self.client.force_authenticate(make_user())
        for key, bad, good in (("honeycomb_ams_minutes", "601", "25.5"), ("honeycomb_ams_purge_g", "-1", "12")):
            res = self.client.patch("/api/v1/settings/", {key: bad}, format="json")
            self.assertEqual(res.status_code, 400, (key, res.data))
            res = self.client.patch("/api/v1/settings/", {key: good}, format="json")
            self.assertEqual(res.status_code, 200, (key, res.data))
        self.assertEqual(services._ams(2), (Decimal("24"), 51))  # 2 x 25.5 min, rounded

    def test_no_white_filament_means_no_line_art_price(self):
        Setting.objects.filter(key="honeycomb_white_filament_profile").delete()
        from django.core.cache import cache

        cache.clear()
        # a two-colour frame without a white filament is not offered; the desk-stand honeycomb is
        lines = self.client.get(f"{BASE}options/?style=line").data["frames"]
        self.assertFalse(any(f["id"] == self.small.pk for f in lines))
        honeycomb = self.client.get(f"{BASE}options/").data["frames"]
        self.assertIsNotNone(next(f for f in honeycomb if f["id"] == self.hc_small.pk)["from_price"])

    def test_odd_mesh_sizes_share_the_slider_step(self):
        a = services._mesh_stats(self.small, "portrait", 3.5000001)
        b = services._mesh_stats(self.small, "portrait", 3.5)
        self.assertEqual(a, b)


class LineDesignTests(LineFrames):
    def test_a_line_art_design_is_priced_with_both_filaments(self):
        from apps.honeycomb.models import HoneycombDesign, HoneycombDesignPrice
        from apps.honeycomb.tests.test_designs import stand_in_build, stand_in_package, stand_in_prepare
        from apps.core import storage

        design = HoneycombDesign.objects.create(name="Lotus", status="ready", settings={"style": "line"},
                                                art_key="a.jpg", prepared_key="catalog/honeycomb-designs/x/p.png")
        with open(services.REFERENCE, "rb") as fh:
            storage.put_bytes(design.prepared_key, fh.read(), "image/png")
        self.assertEqual(services._clean_design_settings({"style": "line", "mesh": 5})["style"], "line")
        FrameSize.objects.exclude(pk=self.small.pk).update(active=False)
        used = []

        def slice_part(stl, profiles):
            used.append(profiles["filament"].profile.name)
            return answer()

        def build_line(la, settings, spec, label):  # the stand-in build, in two colours
            parts, preview, stats = stand_in_build(la, settings, spec, label)
            return {f"{label}_black.stl": b"b", f"{label}_white.stl": b"w"}, preview, stats

        with mock.patch.object(engine, "build_parts", side_effect=build_line),                 mock.patch.object(engine, "package", side_effect=stand_in_package),                 mock.patch(SLICER, side_effect=slice_part), self.captureOnCommitCallbacks(execute=True):
            services.reprice_design(actor=None, design_id=design.pk)
        row = HoneycombDesignPrice.objects.get(design=design, frame=self.small)
        self.assertEqual(row.quote.status, "priced", row.quote.failure_reason)
        self.assertEqual(row.quote.settings["style"], "line")
        self.assertEqual(sorted(used), ["Matte black PLA", "Matte white PLA"])


class LineQuoteTests(LineFrames):
    def test_a_line_art_piece_is_built_in_two_colours_and_priced_with_both_filaments(self):
        quote = self.ready_quote()
        art = engine._area(self.small.spec("portrait")["art_poly"])
        body = {"frame": self.small.pk, "settings": {"style": "line", "lines": 0.8}, "black_mm2": 0.2 * art}
        used = []

        def slice_part(stl, profiles):
            used.append(profiles["filament"].profile.name)
            return answer(minutes=100, grams=40.0)

        with mock.patch(SLICER, side_effect=slice_part), self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{BASE}quotes/{quote.token}/price/", body, format="json")
        self.assertEqual(res.status_code, 202, res.data)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "priced", quote.failure_reason)
        self.assertEqual(quote.settings["style"], "line")
        self.assertEqual(sorted(n.rsplit("_", 1)[-1] for n in quote.sliced_keys), ["black.stl", "white.stl"])
        self.assertEqual(sorted(used), ["Matte black PLA", "Matte white PLA"])
        # two parts, plus the AMS allowance (15 g, 20 min by default)
        self.assertEqual((quote.final_grams, quote.final_minutes), (Decimal("95.00"), 220))
        self.assertEqual(quote.slice_profiles["filament_white"], white_profile().current.pk)

    def test_two_panels_are_two_plates_each_with_its_allowance(self):
        quote = self.ready_quote()
        art = engine._area(self.large.spec("portrait")["art_poly"])
        used = []

        def slice_part(stl, profiles):
            used.append(profiles["filament"].profile.name)
            return answer(minutes=100, grams=40.0)

        with mock.patch(SLICER, side_effect=slice_part), self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{BASE}quotes/{quote.token}/price/",
                             {"frame": self.large.pk, "settings": {"style": "line"}, "black_mm2": 0.2 * art},
                             format="json")
        quote.refresh_from_db()
        self.assertEqual(quote.status, "priced", quote.failure_reason)
        # two black, two white and the joiner (black, counted twice), plus two allowances (2 x 15 g, 2 x 20 min)
        self.assertEqual(sorted(used), ["Matte black PLA"] * 3 + ["Matte white PLA"] * 2)
        self.assertEqual((quote.final_grams, quote.final_minutes), (Decimal(40 * 6 + 30), 100 * 6 + 40))
        est = services.line_estimate(self.large, "portrait", black_mm2=Decimal(str(0.2 * art)), mesh=4.5)
        one = services.line_estimate(self.small, "portrait", black_mm2=Decimal(0), mesh=4.5)
        self.assertGreater(est["minutes"], one["minutes"] + 40 - 1)

    def test_a_honeycomb_piece_has_no_allowance(self):
        quote = self.ready_quote()
        self.price(quote, size=self.hc_small)
        quote.refresh_from_db()
        self.assertEqual((quote.final_grams, quote.final_minutes), (Decimal("40.00"), 100))
        self.assertNotIn("filament_white", quote.slice_profiles)

    def test_a_missing_white_profile_takes_the_frame_off_the_store(self):
        # a two-colour frame without a white filament is not offered (#327): the price request is refused at once,
        # instead of failing after the build
        SlicerProfile.objects.filter(name="Matte white PLA").update(active=False)
        quote = self.ready_quote()
        art = engine._area(self.small.spec("portrait")["art_poly"])
        with mock.patch(SLICER, return_value=answer()) as sliced, self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{BASE}quotes/{quote.token}/price/",
                                   {"frame": self.small.pk, "settings": {"style": "line"}, "black_mm2": 0.2 * art},
                                   format="json")
        self.assertEqual(res.status_code, 404)
        sliced.assert_not_called()
        quote.refresh_from_db()
        self.assertEqual(quote.status, HoneycombQuote.Status.READY)
        self.assertIn("white filament", services.offer_problem(self.small))
