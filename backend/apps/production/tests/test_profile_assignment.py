"""Print profiles per product type and per size (production.profiles.resolve; docs/06; #239)."""
from unittest import mock

from apps.catalog.models import LithophaneSize
from apps.core.models import AuditLog, Setting
from apps.core.tests.factories import make_user
from apps.production import profiles
from apps.production.models import SlicerProfile
from apps.production.slicer import SliceResult
from apps.store.models import LithophaneQuote
from apps.store.tests.test_quotes import QuoteFixture
from apps.store.tests.test_slice_quote import FAKE_3MF

URL = "/api/v1/slicer-profiles/"


class AssignmentFixture(QuoteFixture):
    def setUp(self):
        super().setUp()
        self.owner = make_user("owner", "Owner")
        self.client.force_authenticate(self.owner)
        self.litho = SlicerProfile.objects.get(name="Lithophane 0.12 mm")
        self.pla = SlicerProfile.objects.get(name="PLA Basic")
        self.fine = profiles.create_profile(actor=self.owner, name="Lithophane 0.08 mm", kind="process",
                                            base_preset="process_lithophane.json",
                                            overrides={"layer_height": "0.08"})

    def test_slice(self, grams=40.0, minutes=260):
        result = SliceResult(minutes=minutes, grams=grams, layers=1250, gcode_3mf=FAKE_3MF)
        with mock.patch("apps.production.slicer.slice_stl", return_value=result) as slicer, \
                self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"/api/v1/lithophane-sizes/{self.size.pk}/test-slice/")
        self.assertEqual(res.status_code, 202, res.data)
        return LithophaneQuote.objects.get(token=res.data["token"]), slicer


class ResolutionTests(AssignmentFixture):
    def test_the_lithophane_defaults_are_the_seeded_profiles(self):
        chosen = profiles.lithophane_profiles()
        self.assertEqual({k: v.profile.name for k, v in chosen.items()},
                         {"machine": "Bambu Lab A1 0.4 nozzle", "process": "Lithophane 0.12 mm",
                          "filament": "PLA Basic"})

    def test_a_size_override_wins_over_the_default(self):
        self.size.process_profile = self.fine
        chosen = profiles.lithophane_profiles(self.size)
        self.assertEqual((chosen["process"], chosen["filament"].profile), (self.fine.current, self.pla))

    def test_the_honeycomb_defaults_are_the_seeded_profiles(self):
        chosen = profiles.resolve("honeycomb")
        self.assertEqual((chosen["process"].profile.name, chosen["filament"].profile.name),
                         ("Honeycomb 0.20 mm", "Matte black PLA"))
        self.assertEqual(chosen["process"].settings["wall_generator"], "arachne")
        self.assertEqual(chosen["process"].settings["layer_height"], "0.2")
        self.assertEqual(chosen["filament"].settings["nozzle_temperature"], ["215"])

    def test_the_seeded_honeycomb_overrides_pass_the_edit_checks(self):
        for name in ("Honeycomb 0.20 mm", "Matte black PLA"):
            profile = SlicerProfile.objects.get(name=name)
            base = profiles.base_settings(profile.base_preset)
            self.assertEqual(profiles.check_overrides(base, profile.current.overrides, profile.kind),
                             profile.current.overrides)

    def test_no_default_is_a_clear_error(self):
        Setting.objects.filter(key__startswith="honeycomb_").delete()
        with self.assertRaises(Exception) as ctx:
            profiles.resolve("honeycomb")
        self.assertEqual(ctx.exception.code, "slicer_profile_missing")
        Setting.objects.filter(key="lithophane_filament_profile").delete()
        with self.assertRaises(Exception) as ctx:
            profiles.lithophane_profiles(self.size)
        self.assertEqual(ctx.exception.code, "slicer_profile_missing")

    def test_quote_slicing_uses_the_sizes_profiles_and_records_them(self):
        LithophaneSize.objects.filter(pk=self.size.pk).update(process_profile=self.fine)
        quote, slicer = self.test_slice()
        self.assertEqual(slicer.call_args.kwargs["profiles"]["process"], self.fine.current)
        self.assertEqual(quote.slice_profiles["process"], self.fine.current_id)


class DefaultsApiTests(AssignmentFixture):
    def test_get_and_set_the_defaults(self):
        data = self.client.get(f"{URL}defaults/").data
        self.assertEqual(data["lithophane_process_profile"], self.litho.pk)
        self.assertEqual(data["honeycomb_process_profile"], SlicerProfile.objects.get(name="Honeycomb 0.20 mm").pk)
        res = self.client.patch(f"{URL}defaults/", {"lithophane_process_profile": self.fine.pk,
                                                    "honeycomb_filament_profile": self.pla.pk}, format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["lithophane_process_profile"], res.data["honeycomb_filament_profile"]),
                         (self.fine.pk, self.pla.pk))
        self.assertEqual(profiles.lithophane_profiles()["process"], self.fine.current)
        self.assertTrue(AuditLog.objects.filter(row_id="slicer_profile_defaults").exists())
        res = self.client.patch(f"{URL}defaults/", {"honeycomb_filament_profile": None}, format="json")
        self.assertIsNone(res.data["honeycomb_filament_profile"])

    def test_wrong_kind_inactive_unknown_or_cleared_lithophane_is_refused(self):
        spare = profiles.create_profile(actor=self.owner, name="Spare", kind="process",
                                        base_preset="process_lithophane.json", overrides={})
        profiles.edit_profile(actor=self.owner, profile=spare, active=False)
        res = self.client.patch(f"{URL}defaults/", {"lithophane_process_profile": self.pla.pk,
                                                    "lithophane_filament_profile": None,
                                                    "honeycomb_process_profile": spare.pk,
                                                    "nope": 1, "slicer_machine_profile": "1"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(set(res.data["error"]["fields"]),
                         {"lithophane_process_profile", "lithophane_filament_profile", "honeycomb_process_profile",
                          "nope", "slicer_machine_profile"})
        self.assertEqual(profiles.defaults()["lithophane_process_profile"], self.litho.pk)  # nothing saved

    def test_a_profile_in_use_cannot_be_made_inactive(self):
        LithophaneSize.objects.filter(pk=self.size.pk).update(filament_profile=self.pla)
        Setting.objects.filter(key="lithophane_filament_profile").delete()  # used by the size alone now
        res = self.client.patch(f"{URL}{self.pla.pk}/", {"active": False}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "profile_in_use"))
        res = self.client.patch(f"{URL}{self.fine.pk}/", {"active": False}, format="json")
        self.assertEqual(res.status_code, 200)  # nothing uses it

    def test_a_body_that_is_not_an_object_or_a_boolean_id_is_refused(self):
        for body in ([1], "x"):
            with self.subTest(body):
                self.assertEqual(self.client.patch(f"{URL}defaults/", body, format="json").status_code, 400)
        res = self.client.patch(f"{URL}defaults/", {"slicer_machine_profile": True}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_permissions(self):
        self.client.force_authenticate(make_user("packer", "Packing"))
        self.assertEqual(self.client.get(f"{URL}defaults/").status_code, 403)
        self.assertEqual(self.client.patch(f"{URL}defaults/", {}, format="json").status_code, 403)
        self.client.force_authenticate(make_user("pm", "Production Manager"))
        res = self.client.patch(f"{URL}defaults/", {"lithophane_process_profile": self.fine.pk}, format="json")
        self.assertEqual(res.status_code, 200)


class SizeOverrideTests(AssignmentFixture):
    def url(self):
        return f"/api/v1/lithophane-sizes/{self.size.pk}/"

    def test_a_size_takes_an_active_profile_of_the_right_kind(self):
        res = self.client.patch(self.url(), {"process_profile": self.fine.pk}, format="json")
        self.assertEqual((res.status_code, res.data["process_profile"]), (200, self.fine.pk))
        self.assertTrue(AuditLog.objects.filter(table_name="catalog_lithophanesize",
                                                after_json__process_profile=self.fine.pk).exists())
        res = self.client.patch(self.url(), {"filament_profile": self.litho.pk}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("filament_profile", res.data["error"]["fields"])
        res = self.client.patch(self.url(), {"process_profile": None}, format="json")
        self.assertIsNone(res.data["process_profile"])


class PricesAndTestSliceTests(AssignmentFixture):
    def test_a_profile_edit_leaves_priced_quotes_alone(self):
        quote, _ = self.test_slice()
        price, recorded = quote.final_price, dict(quote.slice_profiles)
        profiles.edit_profile(actor=self.owner, profile=self.litho, overrides={"wall_loops": "3"})
        quote.refresh_from_db()
        self.assertEqual((quote.final_price, quote.slice_profiles), (price, recorded))
        self.assertNotEqual(profiles.lithophane_profiles()["process"].pk, recorded["process"])

    def test_the_test_slice_shows_its_versions_and_the_one_before(self):
        self.test_slice(grams=40.0, minutes=260)
        profiles.edit_profile(actor=self.owner, profile=self.litho, overrides={"wall_loops": "3"})
        self.test_slice(grams=44.0, minutes=290)
        last = self.client.get(f"/api/v1/lithophane-sizes/{self.size.pk}/").data["last_test"]
        process = {p["kind"]: p for p in last["slice_profiles"]}["process"]
        self.assertEqual((process["name"], process["number"]), ("Lithophane 0.12 mm", 2))
        before = last["previous"]
        self.assertEqual((before["final_grams"], before["final_minutes"]), ("40.00", 260))
        self.assertEqual({p["kind"]: p["number"] for p in before["slice_profiles"]}["process"], 1)
        self.assertEqual((last["final_grams"], last["final_minutes"]), ("44.00", 290))

    def test_a_previous_test_that_never_ran_shows_failed(self):
        import datetime

        from django.utils import timezone

        with mock.patch("apps.store.tasks.slice_quote.delay"), self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/api/v1/lithophane-sizes/{self.size.pk}/test-slice/")  # the worker never runs it
        LithophaneQuote.objects.filter(is_test=True).update(updated_at=timezone.now() - datetime.timedelta(hours=7))
        self.test_slice()
        with self.assertLogs("apps.core.alerts", "ERROR"), self.captureOnCommitCallbacks(execute=True):
            last = self.client.get(f"/api/v1/lithophane-sizes/{self.size.pk}/").data["last_test"]
        self.assertEqual((last["status"], last["previous"]["status"]), ("ready", "failed"))
