"""Honeycomb exact price: build the parts, slice each, fix the final price (docs/06; #247). The build is real; the
slicer is mocked to answer per part (the real-slicer test runs only with SLICER_BIN)."""
import datetime
import io
import logging
import os
import unittest
import zipfile
from decimal import Decimal
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from apps.core import storage
from apps.core.models import Setting
from apps.core.tests.factories import default_photo_products, make_printer, make_user, put_on_sale
from apps.honeycomb import services
from apps.honeycomb.models import FrameSize, HoneycombQuote
from apps.honeycomb.tests.test_quotes import BASE, QuoteFixture
from apps.production.slicer import SliceFailed, SliceResult
from apps.sales import services as sales
from apps.sales.models import Channel

SLICER = "apps.production.slicer.slice_stl"


def answer(minutes=100, grams=40.0):
    return SliceResult(minutes=minutes, grams=grams, layers=30, gcode_3mf=b"3mf")


class PriceFixture(QuoteFixture):
    def setUp(self):
        super().setUp()
        put_on_sale()
        printer = make_printer("A1-03", purchase_cost=Decimal("30000"), parts_budget=Decimal("6000"),
                               resale_value=Decimal("6000"), life_hours=5000)
        Channel.objects.update_or_create(code="website", defaults={"kind": Channel.Kind.STORE,
                                                                   "commission_pct": Decimal("2")})
        Setting.objects.update_or_create(key="store_pricing_printer", defaults={"value": str(printer.pk)})
        self.small = FrameSize.objects.get(name="Small", shape="rect", style="honeycomb")
        self.large = FrameSize.objects.get(name="Large", shape="rect", style="honeycomb")

    def ready_quote(self):
        quote = self.uploaded()
        self.submit(quote)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "ready")
        return quote

    def stats(self, size, orient="portrait"):
        s = services._reference_stats(size, orient)
        return {"lattice_mm2": str(s["lattice_mm2"]), "wall_mm": str(s["wall_mm"])}

    def price(self, quote, size=None, slicer=None, **settings):
        size = size or self.small
        body = {"frame": size.pk, "settings": {"detail": 2, **settings}, **self.stats(size, settings.get("orient",
                                                                                                          "portrait"))}
        with mock.patch(SLICER, **(slicer or {"return_value": answer()})) as sliced, \
                self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{BASE}quotes/{quote.token}/price/", body, format="json")
        return res, sliced


class PriceTests(PriceFixture):
    def test_one_panel_piece_is_built_sliced_and_priced(self):
        quote = self.ready_quote()
        res, sliced = self.price(quote)
        self.assertEqual(res.status_code, 202, res.data)
        self.assertIn("preview_upload_url", res.data)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "priced")
        self.assertEqual(sliced.call_count, 1)
        want = sales.quote_price(grams=Decimal("40.00"), minutes=100, parts=self.small)
        self.assertEqual((quote.final_minutes, quote.final_grams, quote.final_price),
                         (100, Decimal("40.00"), want["suggested_price"]))
        self.assertEqual(quote.price_steps, {k: str(v) for k, v in want.items()})  # kept for the order page (#334)
        self.assertEqual((quote.frame, quote.settings["detail"], quote.frame_spec["shape"]), (self.small, 2, "rect"))
        with zipfile.ZipFile(io.BytesIO(storage.read_bytes(quote.stl_zip_key))) as z:
            self.assertEqual(len([n for n in z.namelist() if n.endswith(".stl")]), 1)  # no stand in it (#336)
        self.assertEqual(len(quote.sliced_keys), 1)
        self.assertTrue(all(storage.exists(k) for k in quote.sliced_keys.values()))
        hc = {"Honeycomb 0.20 mm", "Matte black PLA"}
        used = sliced.call_args.kwargs["profiles"]
        self.assertEqual({used["process"].profile.name, used["filament"].profile.name}, hc)
        self.assertEqual(quote.slice_profiles, {k: v.pk for k, v in used.items()})
        data = self.poll(quote).data
        self.assertEqual((data["status"], data["final_price"]), ("priced", str(quote.final_price)))

    def test_two_panels_and_the_joiner_counted_twice(self):
        quote = self.ready_quote()
        parts = {}

        def per_part(stl, profiles):
            parts[len(parts)] = len(stl)
            return answer(minutes=10, grams=5.0) if len(parts) == 1 else answer(minutes=200, grams=60.0)

        self.price(quote, size=self.large, slicer={"side_effect": per_part})
        quote.refresh_from_db()
        self.assertEqual(quote.status, "priced")
        self.assertEqual(len(parts), 3)  # joiner (sorted first), bottom and top panels
        self.assertEqual((quote.final_minutes, quote.final_grams), (2 * 10 + 200 + 200, Decimal("130.00")))
        self.assertEqual(sorted(quote.sliced_keys)[0].endswith("_joiner_x2.stl"), True)

    def test_the_frames_own_profiles_win_over_the_default(self):
        from apps.production import profiles

        fine = profiles.create_profile(actor=None, name="Honeycomb fine", kind="process",
                                       base_preset="process_standard_0.20.json", overrides={"layer_height": "0.16"})
        FrameSize.objects.filter(pk=self.small.pk).update(process_profile=fine)
        quote = self.ready_quote()
        _, sliced = self.price(quote)
        self.assertEqual(sliced.call_args.kwargs["profiles"]["process"], fine.current)

    def test_a_price_far_above_the_estimate_needs_acceptance(self):
        quote = self.ready_quote()
        self.price(quote, slicer={"return_value": answer(minutes=5000, grams=400.0)})
        data = self.poll(quote).data
        self.assertEqual((data["status"], data["needs_acceptance"]), ("priced", True))
        res = self.client.post(f"{BASE}quotes/{quote.token}/accept/")
        self.assertEqual((res.status_code, res.data["needs_acceptance"]), (200, False))

    def test_close_to_the_estimate_is_accepted_at_once(self):
        quote = self.ready_quote()
        self.price(quote, slicer={"return_value": answer(minutes=1, grams=0.5)})  # below the estimate
        self.assertFalse(self.poll(quote).data["needs_acceptance"])

    def test_a_new_price_drops_the_old_files(self):
        quote = self.ready_quote()
        self.price(quote)
        quote.refresh_from_db()
        old = [quote.stl_zip_key, *quote.sliced_keys.values()]
        self.assertTrue(all(storage.exists(k) for k in old))
        self.price(quote, size=self.large)  # one panel to two: other parts, another run folder
        quote.refresh_from_db()
        self.assertEqual((quote.status, quote.frame, len(quote.sliced_keys)), ("priced", self.large, 3))
        self.assertEqual(quote.price_steps["suggested_price"], str(quote.final_price))  # the new price's steps (#334)
        self.assertFalse(any(storage.exists(k) for k in old))
        self.assertTrue(all(storage.exists(k) for k in quote.sliced_keys.values()))
        self.assertGreater(quote.expires_at, timezone.now() + datetime.timedelta(hours=47))  # a fresh price: 48 h

    def test_only_a_ready_or_priced_quote_can_be_priced(self):
        quote = self.uploaded()
        res, _ = self.price(quote)
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "wrong_status"))
        res = self.client.post(f"{BASE}quotes/{quote.token}/accept/")
        self.assertEqual(res.status_code, 409)

    def test_an_orientation_the_frame_does_not_offer_is_404(self):
        quote = self.ready_quote()
        circle = FrameSize.objects.get(name="Medium", shape="circle", style="honeycomb")
        res, _ = self.price(quote, size=circle, orient="landscape")
        self.assertEqual(res.status_code, 404)

    def test_a_slice_failure_goes_back_to_ready_with_a_message_and_an_alert(self):
        quote = self.ready_quote()
        with self.assertLogs("apps.core.alerts", logging.ERROR):
            self.price(quote, slicer={"side_effect": SliceFailed("code 239")})
        quote.refresh_from_db()
        self.assertEqual(quote.status, "ready")
        self.assertIn("code 239", quote.failure_reason)
        data = self.poll(quote).data
        self.assertEqual(data["message"], services.PRICE_FAILED_MESSAGE)
        self.assertNotIn("239", data["message"])
        self.assertFalse(quote.sliced_keys)

    def test_a_price_stuck_too_long_goes_back_to_ready(self):
        quote = self.ready_quote()
        with mock.patch("apps.honeycomb.tasks.build_quote.delay"):
            self.price(quote)
        HoneycombQuote.objects.filter(pk=quote.pk).update(
            price_started_at=timezone.now() - datetime.timedelta(hours=3))
        with self.assertLogs("apps.core.alerts", logging.ERROR), self.captureOnCommitCallbacks(execute=True):
            data = self.poll(quote).data
        self.assertEqual((data["status"], data["message"]), ("ready", services.PRICE_FAILED_MESSAGE))

    def test_a_slice_finishing_after_the_quote_moved_on_drops_its_files(self):
        quote = self.ready_quote()
        with mock.patch("apps.honeycomb.tasks.slice_quote_parts.delay"):
            self.price(quote)
        quote.refresh_from_db()
        started = quote.price_started_at.isoformat()

        def expire_meanwhile(stl, profiles):
            HoneycombQuote.objects.filter(pk=quote.pk).update(status="expired")
            return answer()

        with mock.patch(SLICER, side_effect=expire_meanwhile), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(services.run_slice_parts(quote.pk, started), "skipped")
        self.assertFalse(storage.exists(f"store/honeycomb/{quote.token}/checked/sliced/"
                                        f"HC-{str(quote.token)[:8]}.gcode.3mf"))

    def test_a_new_price_cannot_start_while_one_is_being_worked_out(self):
        quote = self.ready_quote()
        with mock.patch("apps.honeycomb.tasks.build_quote.delay"):
            self.price(quote)
        res, _ = self.price(quote, detail=3)
        self.assertEqual((res.status_code, res.data["error"]["fields"]["status"]), (409, "pricing"))

class TestSliceTests(PriceFixture):
    def setUp(self):
        super().setUp()
        default_photo_products()  # staff test a product while it is researched (#385)

    def test_staff_test_slice_of_a_frame_with_its_versions_and_files(self):
        self.client.force_authenticate(make_user())
        with mock.patch(SLICER, return_value=answer(minutes=300, grams=90.0)), \
                self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"/api/v1/honeycomb/frame-sizes/{self.small.pk}/test-slice/")
        self.assertEqual(res.status_code, 202, res.data)
        last = self.client.get(f"/api/v1/honeycomb/frame-sizes/{self.small.pk}/").data["last_test"]
        self.assertEqual((last["status"], last["final_minutes"], last["final_grams"]), ("priced", 300, "90.00"))
        self.assertEqual({p["name"] for p in last["slice_profiles"]},
                         {"Bambu Lab A1 0.4 nozzle", "Honeycomb 0.20 mm", "Matte black PLA"})
        self.assertIn("token=", last["zip_url"])
        # never served to customers
        self.assertEqual(self.client.get(f"{BASE}quotes/{res.data['token']}/").status_code, 404)

    def test_production_manager_may_and_packing_may_not_test_slice(self):
        url = f"/api/v1/honeycomb/frame-sizes/{self.small.pk}/test-slice/"
        self.client.force_authenticate(make_user("pm", "Production Manager"))
        with mock.patch("apps.honeycomb.tasks.build_quote.delay"), self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.client.post(url).status_code, 202)
        self.client.force_authenticate(make_user("packer", "Packing"))
        self.assertEqual(self.client.post(url).status_code, 403)

    def test_a_test_quote_is_404_on_every_customer_endpoint(self):
        quote = HoneycombQuote.objects.create(is_test=True, status="priced", final_price=Decimal("1"),
                                              expires_at=timezone.now() + datetime.timedelta(hours=1))
        for action in ("submit/", "upload-links/", "accept/"):
            with self.subTest(action):
                self.assertEqual(self.client.post(f"{BASE}quotes/{quote.token}/{action}").status_code, 404)
        body = {"frame": self.small.pk, "settings": {}, **self.stats(self.small)}
        self.assertEqual(self.client.post(f"{BASE}quotes/{quote.token}/price/", body, format="json").status_code, 404)

    def test_a_test_slice_that_cannot_be_priced_leaves_no_file(self):
        Setting.objects.filter(key="store_pricing_printer").delete()
        self.client.force_authenticate(make_user())
        res = self.client.post(f"/api/v1/honeycomb/frame-sizes/{self.small.pk}/test-slice/")
        self.assertEqual(res.status_code, 409)
        self.assertFalse(HoneycombQuote.objects.exists())
        import pathlib

        from django.conf import settings

        self.assertEqual(list(pathlib.Path(settings.MEDIA_ROOT).rglob("prepared.png")), [])


@unittest.skipUnless(os.environ.get("SLICER_BIN"), "set SLICER_BIN to slice for real (slicer/README.md)")
class RealSlicerTests(PriceFixture):
    def test_a_small_piece_slices_with_the_seeded_honeycomb_profiles(self):
        from PIL import Image

        from apps.honeycomb import engine
        from apps.production.profiles import resolve
        from apps.production.slicer import slice_stl

        with Image.open(services.REFERENCE) as prepared:
            parts, _, _ = engine.build_parts(prepared.copy(), engine.clean_settings({}), self.small.spec(), "T")
        with override_settings(SLICER_BIN=os.environ["SLICER_BIN"]):
            result = slice_stl(next(iter(parts.values())), profiles=resolve("honeycomb", self.small))
        self.assertGreater(result.minutes, 60)
        self.assertGreater(result.grams, 20)

