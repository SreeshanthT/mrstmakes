"""Slicer profile API: create, edit, versions, import a Bambu Studio preset (docs/06 "/slicer-profiles/"; #238)."""
import json
import tempfile
from pathlib import Path

from django.test import override_settings
from rest_framework.test import APITestCase

from apps.core.models import AuditLog
from apps.core.tests.factories import make_user
from apps.production import profiles
from apps.production.models import SlicerProfile, SlicerProfileImport

URL = "/api/v1/slicer-profiles/"
PROCESS = "process_lithophane.json"


class ProfileApiFixture(APITestCase):
    def setUp(self):
        self.owner = make_user("owner", "Owner")
        self.client.force_authenticate(self.owner)
        self.litho = SlicerProfile.objects.get(name="Lithophane 0.12 mm")

    def create(self, **over):
        body = {"name": "Honeycomb 0.20", "kind": "process", "base_preset": PROCESS,
                "overrides": {"layer_height": "0.2", "wall_generator": "arachne"}, "note": "first", **over}
        return self.client.post(URL, body, format="json")


class CreateAndEditTests(ProfileApiFixture):
    def test_create_makes_version_1_with_the_overrides_on_the_base(self):
        res = self.create()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data["kind"], res.data["current"]["number"]), ("process", 1))
        self.assertEqual(res.data["current"]["overrides"], {"layer_height": "0.2", "wall_generator": "arachne"})
        settings = self.client.get(f"{URL}{res.data['id']}/settings/").data["settings"]
        base = profiles.base_settings(PROCESS)
        self.assertEqual(settings, {**base, "layer_height": "0.2", "wall_generator": "arachne"})
        self.assertTrue(AuditLog.objects.filter(table_name="slicer_profile", action="create").exists())

    def test_names_are_unique_and_the_base_must_be_of_the_same_kind(self):
        self.assertEqual(self.create(name="lithophane 0.12 MM").status_code, 400)
        res = self.create(kind="filament")
        self.assertEqual(res.status_code, 400)
        self.assertIn("base_preset", res.data["error"]["fields"])
        self.assertEqual(self.create(base_preset="../x.json").status_code, 400)

    def test_an_edit_of_settings_is_a_new_version_and_the_old_stays(self):
        v1 = self.litho.current
        res = self.client.patch(f"{URL}{self.litho.pk}/", {"overrides": {"wall_loops": 3}, "note": "stronger"},
                                format="json")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((res.data["current"]["number"], res.data["current"]["overrides"]), (2, {"wall_loops": "3"}))
        self.assertEqual(res.data["current"]["note"], "stronger")
        v1.refresh_from_db()
        self.assertEqual(v1.overrides, {})
        versions = self.client.get(f"{URL}{self.litho.pk}/versions/").data
        self.assertEqual([v["number"] for v in versions], [2, 1])
        self.assertNotIn("settings", versions[0])

    def test_name_or_active_alone_and_the_same_overrides_make_no_version(self):
        made = self.create().data
        res = self.client.patch(f"{URL}{made['id']}/", {"name": "Honeycomb fine", "active": False}, format="json")
        self.assertEqual((res.status_code, res.data["name"], res.data["active"]), (200, "Honeycomb fine", False))
        self.assertEqual(res.data["current"]["number"], 1)
        res = self.client.patch(f"{URL}{made['id']}/", {"overrides": made["current"]["overrides"]}, format="json")
        self.assertEqual(res.data["current"]["number"], 1)
        self.assertEqual(self.client.patch(f"{URL}{made['id']}/", {"name": "PLA BASIC"}, format="json").status_code,
                         400)

    def test_a_profile_in_use_is_never_made_inactive_but_may_be_renamed(self):
        res = self.client.patch(f"{URL}{self.litho.pk}/", {"active": False}, format="json")
        self.assertEqual((res.status_code, res.data["error"]["code"]), (409, "profile_in_use"))
        res = self.client.patch(f"{URL}{self.litho.pk}/", {"name": "Litho fine", "overrides": {"wall_loops": 3}},
                                format="json")
        self.assertEqual(res.status_code, 200)  # found by id, so a new name changes nothing for slicing
        self.assertEqual(profiles.lithophane_profiles()["process"].profile_id, self.litho.pk)

    def test_the_database_refuses_a_name_in_another_case(self):
        from django.db import IntegrityError, transaction

        with self.assertRaises(IntegrityError), transaction.atomic():
            SlicerProfile.objects.create(name="pla basic", kind="filament", base_preset="filament_pla.json")

    def test_no_delete_and_no_put(self):
        self.assertEqual(self.client.delete(f"{URL}{self.litho.pk}/").status_code, 405)
        self.assertEqual(self.client.put(f"{URL}{self.litho.pk}/", {}, format="json").status_code, 405)

    def test_fields_lists_the_curated_settings_and_base_presets(self):
        data = self.client.get(f"{URL}fields/").data
        self.assertEqual(data["curated"]["process"]["wall_generator"]["choices"], ["classic", "arachne"])
        self.assertEqual({p["file"]: p["kind"] for p in data["base_presets"]},
                         {"machine_a1_0.4.json": "machine", PROCESS: "process", "filament_pla.json": "filament",
                          "process_standard_0.20.json": "process", "filament_pla_matte.json": "filament"})


class OverrideCheckTests(ProfileApiFixture):
    def bad(self, overrides, kind="process", preset=PROCESS):
        res = self.create(kind=kind, base_preset=preset, overrides=overrides)
        self.assertEqual(res.status_code, 400, res.data)
        return res.data["error"]["fields"]["overrides"]

    def test_every_curated_setting_exists_in_its_base_preset(self):
        for kind, preset in (("process", PROCESS), ("filament", "filament_pla.json")):
            base = profiles.base_settings(preset)
            for key in profiles.CURATED[kind]:
                with self.subTest(key):
                    self.assertIn(key, base)

    def test_unknown_and_metadata_keys_are_refused(self):
        errors = self.bad({"no_such_setting": "1", "name": "x", "inherits": "y", "compatible_printers": ["z"]})
        self.assertEqual(set(errors), {"no_such_setting", "name", "inherits", "compatible_printers"})

    def test_types_follow_the_base_and_curated_ranges(self):
        errors = self.bad({"layer_height": "fine", "sparse_infill_density": "150%", "wall_loops": "2.5",
                           "wall_generator": "spiral", "detect_thin_wall": "yes", "outer_wall_speed": 5000,
                           "bridge_flow": "lots", "top_surface_pattern": ["a"]})
        self.assertEqual(set(errors), {"layer_height", "sparse_infill_density", "wall_loops", "wall_generator",
                                       "detect_thin_wall", "outer_wall_speed", "bridge_flow",
                                       "top_surface_pattern"})

    def test_values_are_put_in_the_slicers_form(self):
        res = self.create(overrides={"outer_wall_speed": 70, "sparse_infill_density": "15", "layer_height": 0.2,
                                     "detect_thin_wall": True, "bridge_flow": 0.12345678,
                                     "initial_layer_line_width": "110%"})
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["current"]["overrides"],
                         {"outer_wall_speed": ["70"], "sparse_infill_density": "15%", "layer_height": "0.2",
                          "detect_thin_wall": "1", "bridge_flow": "0.12345678", "initial_layer_line_width": "110%"})

    def test_an_empty_base_list_takes_any_length(self):
        res = self.create(name="A1 no zone", kind="machine", base_preset="machine_a1_0.4.json",
                          overrides={"bed_exclude_area": ["0x0", "10x0", "10x10"]})
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data["current"]["overrides"]["bed_exclude_area"], ["0x0", "10x0", "10x10"])

    def test_a_list_must_keep_its_length(self):
        self.assertIn("outer_wall_speed", self.bad({"outer_wall_speed": ["70", "80"]}))

    def test_filament_settings_are_checked_too(self):
        errors = self.bad({"nozzle_temperature": 500, "filament_flow_ratio": "x"}, kind="filament",
                          preset="filament_pla.json")
        self.assertEqual(set(errors), {"nozzle_temperature", "filament_flow_ratio"})


def system_presets(root: Path) -> None:
    """A tiny stand-in for the slicer's BBL folder: the base's settings under a common parent."""
    base = profiles.base_settings(PROCESS)
    folder = root / "process"
    folder.mkdir(parents=True)
    common = {k: v for k, v in base.items() if k not in profiles.METADATA}
    (folder / "fdm_process_common.json").write_text(json.dumps({**common, "name": "fdm_process_common"}))
    (folder / "standard.json").write_text(json.dumps(
        {"name": "0.20mm Standard @BBL A1", "inherits": "fdm_process_common", "layer_height": "0.2"}))


class ImportTests(ProfileApiFixture):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        system_presets(Path(tmp.name))
        override = override_settings(SLICER_SYSTEM_PRESETS_DIR=tmp.name)
        override.enable()
        self.addCleanup(override.disable)

    def upload(self, preset, name="Honeycomb", kind="process"):
        with self.captureOnCommitCallbacks(execute=True):
            res = self.client.post(f"{URL}import/", {"name": name, "kind": kind, "preset": preset}, format="json")
        return res

    def test_a_bambu_preset_is_flattened_and_keeps_only_what_differs(self):
        preset = {"name": "My honeycomb", "inherits": "0.20mm Standard @BBL A1", "from": "User",
                  "wall_generator": "arachne", "made_up_key": "1", "version": "2.0.0.0"}
        res = self.upload(preset)
        self.assertEqual((res.status_code, res.data["status"]), (202, "pending"))
        row = self.client.get(f"/api/v1/slicer-profile-imports/{res.data['id']}/").data
        self.assertEqual((row["status"], [d["key"] for d in row["dropped_keys"]]), ("done", ["made_up_key"]), row)
        profile = SlicerProfile.objects.get(pk=row["profile"])
        self.assertEqual((profile.name, profile.kind, profile.base_preset), ("Honeycomb", "process", PROCESS))
        self.assertEqual(profile.current.overrides, {"layer_height": "0.2", "wall_generator": "arachne"})
        self.assertEqual(profile.current.created_by, self.owner)
        self.assertIn("My honeycomb", profile.current.note)

    def test_an_unknown_or_odd_parent_fails_with_a_reason(self):
        for name, inherits, reason in (("A", "0.08mm Extra Fine @BBL X1C", "0.08mm Extra Fine"),
                                       ("B", ["0.20mm Standard @BBL A1"], "inherits")):
            res = self.upload({"name": "x", "inherits": inherits}, name=name)
            row = SlicerProfileImport.objects.get(pk=res.data["id"])
            self.assertEqual(row.status, "failed")
            self.assertIn(reason, row.failure_reason)
        self.assertFalse(SlicerProfile.objects.filter(name__in=["A", "B"]).exists())

    def test_a_bad_value_is_left_out_with_a_readable_reason(self):
        res = self.upload({"name": "y", "inherits": "0.20mm Standard @BBL A1", "wall_loops": "many"}, name="Other")
        row = SlicerProfileImport.objects.get(pk=res.data["id"])
        self.assertEqual(row.status, "done")
        self.assertEqual(row.dropped_keys, [{"key": "wall_loops", "reason": "wall_loops must be a whole number."}])
        self.assertEqual(row.profile.current.overrides, {"layer_height": "0.2"})

    def test_a_missing_system_preset_folder_says_so(self):
        with override_settings(SLICER_SYSTEM_PRESETS_DIR="/no/such/folder"):
            res = self.upload({"name": "x", "inherits": "0.20mm Standard @BBL A1"})
        row = SlicerProfileImport.objects.get(pk=res.data["id"])
        self.assertEqual(row.status, "failed")
        self.assertIn("not available on this worker", row.failure_reason)

    def test_an_unexpected_error_fails_the_import_instead_of_leaving_it_pending(self):
        from unittest import mock

        with mock.patch.object(profiles, "flatten", side_effect=RuntimeError("boom")), \
                self.assertLogs("apps.production.profiles", "ERROR"):
            res = self.upload({"name": "x", "inherits": "0.20mm Standard @BBL A1"})
        row = SlicerProfileImport.objects.get(pk=res.data["id"])
        self.assertEqual(row.status, "failed")
        self.assertIn("RuntimeError", row.failure_reason)

    def test_a_taken_name_or_a_non_object_is_refused_at_once(self):
        self.assertEqual(self.upload({"name": "x"}, name="PLA Basic").status_code, 400)
        self.assertEqual(self.upload(["not", "an", "object"]).status_code, 400)
        self.assertEqual(self.upload({"name": "x"}, kind="machine").status_code, 400)
        self.assertFalse(SlicerProfileImport.objects.exists())


class PermissionTests(ProfileApiFixture):
    def test_production_manager_may_edit(self):
        self.client.force_authenticate(make_user("pm", "Production Manager"))
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(self.create().status_code, 201)
        res = self.client.patch(f"{URL}{self.litho.pk}/", {"overrides": {"wall_loops": 3}}, format="json")
        self.assertEqual(res.status_code, 200)

    def test_other_roles_and_anonymous_are_refused(self):
        for role in ("Packing", "Support"):
            self.client.force_authenticate(make_user(role.lower(), role))
            with self.subTest(role):
                self.assertEqual(self.client.get(URL).status_code, 403)
                self.assertEqual(self.create().status_code, 403)
                self.assertEqual(self.client.get(f"{URL}fields/").status_code, 403)
                self.assertEqual(self.client.post(f"{URL}import/", {}, format="json").status_code, 403)
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(URL).status_code, 401)
