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


class LineEstimateTests(PriceFixture):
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
        res = self.estimate(style="line")
        self.assertEqual(res.status_code, 400)
        self.assertIn("black_mm2", res.data["error"]["fields"])
        # the honeycomb body is unchanged
        self.assertEqual(self.estimate(**self.stats(self.small)).status_code, 200)
        self.assertEqual(self.estimate().status_code, 400)

    def test_the_ams_allowance_is_in_the_estimate(self):
        black = Decimal(str(0.2 * engine._area(self.small.spec("portrait")["art_poly"])))
        base = services.line_estimate(self.small, "portrait", black_mm2=black, mesh=4.5)
        Setting.objects.update_or_create(key="honeycomb_ams_minutes", defaults={"value": "50"})
        Setting.objects.update_or_create(key="honeycomb_ams_purge_g", defaults={"value": "40"})
        more = services.line_estimate(self.small, "portrait", black_mm2=black, mesh=4.5)
        self.assertEqual((more["minutes"] - base["minutes"], more["grams"] - base["grams"]), (30, Decimal("25.00")))

    def test_options_give_a_line_art_from_price_and_the_line_numbers(self):
        data = self.client.get(f"{BASE}options/").data
        small = next(f for f in data["frames"] if f["id"] == self.small.pk)
        self.assertIsNotNone(small["line_from_price"])
        self.assertNotEqual(small["line_from_price"], small["from_price"])
        self.assertEqual((data["engine"]["line_step"], data["engine"]["styles"]), (engine.LINE_STEP,
                                                                                    ["honeycomb", "line"]))


class LineQuoteTests(PriceFixture):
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

    def test_a_honeycomb_piece_has_no_allowance(self):
        quote = self.ready_quote()
        self.price(quote)
        quote.refresh_from_db()
        self.assertEqual((quote.final_grams, quote.final_minutes), (Decimal("40.00"), 100))
        self.assertNotIn("filament_white", quote.slice_profiles)

    def test_a_missing_white_profile_fails_the_price_with_the_reason(self):
        SlicerProfile.objects.filter(name="Matte white PLA").update(active=False)
        quote = self.ready_quote()
        art = engine._area(self.small.spec("portrait")["art_poly"])
        with mock.patch(SLICER, return_value=answer()), self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{BASE}quotes/{quote.token}/price/",
                             {"frame": self.small.pk, "settings": {"style": "line"}, "black_mm2": 0.2 * art},
                             format="json")
        quote.refresh_from_db()
        self.assertEqual(quote.status, HoneycombQuote.Status.READY)
        self.assertIn("filament", quote.failure_reason)
