"""Versioned slicer profiles (production/profiles.py; docs/05 "slicer_profile"; #237)."""
import json

from django.test import TestCase

from apps.core.exceptions import DomainError
from apps.core.models import AuditLog
from apps.core.tests.factories import make_user
from apps.production import profiles
from apps.production.models import SlicerProfile, SlicerProfileVersion
from apps.production.profiles import PRESETS_DIR

SEEDED = {"Bambu Lab A1 0.4 nozzle": ("machine", "machine_a1_0.4.json"),
          "Lithophane 0.12 mm": ("process", "process_lithophane.json"),
          "PLA Basic": ("filament", "filament_pla.json")}


class SeededProfileTests(TestCase):
    def test_the_old_preset_files_are_version_1_unchanged(self):
        for name, (kind, preset) in SEEDED.items():
            with self.subTest(name):
                profile = SlicerProfile.objects.get(name=name)
                self.assertEqual((profile.kind, profile.base_preset, profile.active), (kind, preset, True))
                self.assertEqual((profile.current.number, profile.current.overrides), (1, {}))
                on_disk = json.loads((PRESETS_DIR / preset).read_text(encoding="utf-8"))
                self.assertEqual(profile.current.settings, on_disk)  # so lithophane prices do not move

    def test_lithophanes_slice_with_the_current_versions(self):
        chosen = profiles.lithophane_profiles()
        self.assertEqual({k: v.profile.name for k, v in chosen.items()},
                         {kind: name for name, (kind, _) in SEEDED.items()})
        self.assertEqual(profiles.version_ids(chosen), {k: v.pk for k, v in chosen.items()})

    def test_a_missing_profile_is_a_clear_error(self):
        SlicerProfile.objects.filter(name="PLA Basic").update(current=None)
        with self.assertRaises(DomainError) as ctx:
            profiles.lithophane_profiles()
        self.assertEqual(ctx.exception.code, "slicer_profile_missing")

    def test_an_inactive_profile_is_not_used(self):
        SlicerProfile.objects.filter(name="Lithophane 0.12 mm").update(active=False)
        with self.assertRaises(DomainError) as ctx:
            profiles.lithophane_profiles()
        self.assertEqual(ctx.exception.code, "slicer_profile_missing")


class NewVersionTests(TestCase):
    def setUp(self):
        self.owner = make_user()
        self.profile = SlicerProfile.objects.get(name="Lithophane 0.12 mm")
        self.v1 = self.profile.current

    def test_an_edit_is_a_new_version_and_the_old_one_stays(self):
        v2 = profiles.new_version(actor=self.owner, profile=self.profile, overrides={"layer_height": "0.16"},
                                  note="faster")
        self.profile.refresh_from_db()
        self.assertEqual((v2.number, self.profile.current, v2.note, v2.created_by), (2, v2, "faster", self.owner))
        self.assertEqual(v2.settings["layer_height"], "0.16")
        self.assertEqual({k: v for k, v in v2.settings.items() if k != "layer_height"},
                         {k: v for k, v in self.v1.settings.items() if k != "layer_height"})
        self.v1.refresh_from_db()
        self.assertNotEqual(self.v1.settings["layer_height"], "0.16")
        self.assertTrue(AuditLog.objects.filter(action="update", table_name="slicer_profile",
                                                row_id=str(self.profile.pk)).exists())

    def test_overrides_always_start_from_the_base_not_the_previous_version(self):
        profiles.new_version(actor=self.owner, profile=self.profile, overrides={"layer_height": "0.16"})
        v3 = profiles.new_version(actor=self.owner, profile=self.profile, overrides={"wall_loops": "3"})
        self.assertEqual(v3.number, 3)
        self.assertEqual(v3.settings["layer_height"], self.v1.settings["layer_height"])
        self.assertEqual(v3.settings["wall_loops"], "3")

    def test_a_saved_version_is_never_changed_or_deleted(self):
        self.v1.note = "edited"
        with self.assertRaises(ValueError):
            self.v1.save()
        with self.assertRaises(ValueError):
            self.v1.delete()
        versions = SlicerProfileVersion.objects.filter(pk=self.v1.pk)
        with self.assertRaises(ValueError):
            versions.update(note="edited")
        with self.assertRaises(ValueError):
            versions.delete()
        with self.assertRaises(ValueError):
            SlicerProfileVersion.objects.bulk_update([self.v1], ["note"])
        self.assertEqual(SlicerProfileVersion.objects.get(pk=self.v1.pk).note,
                         "Preset used before profiles were editable.")

    def test_only_a_bundled_preset_can_be_a_base(self):
        for name in ("../settings.py", "nope.json", "machine_a1_0.4", "..\\x.json"):
            with self.subTest(name), self.assertRaises(DomainError) as ctx:
                profiles.base_settings(name)
            self.assertEqual(ctx.exception.code, "unknown_base_preset")
