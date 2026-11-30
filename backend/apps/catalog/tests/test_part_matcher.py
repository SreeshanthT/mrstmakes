"""Object name to part (docs/04 "Batches follow the printer", step 4)."""
from django.test import TestCase

from apps.catalog import services
from apps.catalog.matching import IMPLICIT, PartMatcher, base_name, match_part, without_extension
from apps.core.tests.factories import make_product, make_user


class PartMatcherTests(TestCase):
    def setUp(self):
        self.actor = make_user("maker", "Production")
        self.dino = make_product("DINO-01", name="Dino")
        self.parts = {
            name: services.create_part(actor=self.actor, product_id=self.dino.pk, name=name, qty_per_product=qty)
            for name, qty in (("Head", 1), ("Body", 1), ("Tail", 1), ("Leg", 4), ("Back-Leg", 2), ("Leg-1", 1))
        }

    def test_names(self):
        cases = {
            "Leg": "Leg",
            "leg": "Leg",
            "  LEG  ": "Leg",
            "leg.stl": "Leg",
            "Leg.STEP": "Leg",
            "DINO-01_Leg": "Leg",
            "dino-01-leg": "Leg",
            "Leg_3": "Leg",
            "Leg (2)": "Leg",
            "Leg-12": "Leg",
            "DINO-01_Leg_2.stl": "Leg",
            "DINO-01_Back-Leg": "Back-Leg",  # the longest part name wins
            "Leg-1": "Leg-1",  # a part named like a copy still matches itself
            "Leg-1.stl": "Leg-1",
            "DINO-01_Leg-1.stl": "Leg-1",
            "Leg-2": "Leg",
            "Leg.stl (2)": "Leg",
            "Leg_2_3": "Leg",
            "DINO_": None,
            "Head.3mf": "Head",
            "Tail (10).stl": "Tail",
            "Legs": None,
            "Heading": None,
            "Wing": None,
            "": None,
            ".stl": None,
        }
        matcher = PartMatcher(self.dino)
        for name, expected in cases.items():
            with self.subTest(name=name):
                part = matcher.match(name)
                self.assertEqual(part.name if part else None, expected)

    def test_alias_comes_first(self):
        services.add_alias(actor=self.actor, part_id=self.parts["Tail"].pk, alias="DINO-01_Leg")
        self.assertEqual(match_part(self.dino, "dino-01_leg").name, "Tail")
        self.assertEqual(match_part(self.dino, "DINO-01_Leg (3).stl").name, "Tail")

    def test_inactive_parts_and_their_aliases_match_nothing(self):
        services.add_alias(actor=self.actor, part_id=self.parts["Head"].pk, alias="skull")
        services.update_part(actor=self.actor, part_id=self.parts["Head"].pk, active=False)
        matcher = PartMatcher(self.dino)
        self.assertIsNone(matcher.match("Head"))
        self.assertIsNone(matcher.match("skull"))

    def test_a_product_without_parts_takes_every_name(self):
        keychain = make_product("KEY-01", name="Keychain")
        self.assertEqual(match_part(keychain, "anything at all.stl"), IMPLICIT)

    def test_a_product_whose_parts_are_all_inactive_still_needs_a_part(self):
        cat = make_product("CAT-01", name="Cat")
        ear = services.create_part(actor=self.actor, product_id=cat.pk, name="Ear", qty_per_product=2)
        services.update_part(actor=self.actor, part_id=ear.pk, active=False)
        self.assertIsNone(match_part(cat, "Ear"))

    def test_remember_alias_makes_the_next_copies_match(self):
        self.assertIsNone(match_part(self.dino, "dino_v3_left_foot_2.stl"))
        alias = services.remember_alias(actor=self.actor, part=self.parts["Leg"], object_name="dino_v3_left_foot_2.stl")
        self.assertEqual(alias.alias, "dino_v3_left_foot_2")
        matcher = PartMatcher(self.dino)
        for name in ("dino_v3_left_foot", "DINO_V3_LEFT_FOOT (4)", "dino_v3_left_foot_7.stl"):
            with self.subTest(name=name):
                self.assertEqual(matcher.match(name).name, "Leg")

    def test_split_objects_that_differ_by_number_are_different_parts(self):
        # Bambu Studio names split pieces Part_1, Part_2 ...: each can be remembered for its own part
        services.remember_alias(actor=self.actor, part=self.parts["Head"], object_name="Part_1.stl")
        services.remember_alias(actor=self.actor, part=self.parts["Body"], object_name="Part_2.stl")
        matcher = PartMatcher(self.dino)
        self.assertEqual(matcher.match("Part_1").name, "Head")
        self.assertEqual(matcher.match("part_2.STL").name, "Body")
        self.assertIsNone(matcher.match("Part_3"))  # the shared base "Part" means neither: review

    def test_an_exact_alias_beats_another_aliases_base_name(self):
        for first, second in ((("piece_1", "Body"), ("piece", "Head")), (("piece", "Head"), ("piece_1", "Body"))):
            with self.subTest(order=(first, second)):
                for alias, part in (first, second):
                    services.add_alias(actor=self.actor, part_id=self.parts[part].pk, alias=alias)
                matcher = PartMatcher(self.dino)
                self.assertEqual(matcher.match("piece").name, "Head")
                self.assertEqual(matcher.match("piece_1").name, "Body")
                from apps.catalog.models import PartAlias

                PartAlias.objects.all().delete()

    def test_an_inactive_longer_part_falls_back_to_the_shorter_one(self):
        services.update_part(actor=self.actor, part_id=self.parts["Back-Leg"].pk, active=False)
        self.assertEqual(match_part(self.dino, "DINO-01_Back-Leg").name, "Leg")  # by the rules: ends in -Leg

    def test_unicode_forms_match(self):
        cat = make_product("CAT-01", name="Cat")
        services.create_part(actor=self.actor, product_id=cat.pk, name="Pat\u00e9", qty_per_product=1)
        self.assertEqual(match_part(cat, "Pate\u0301.stl").name, "Pat\u00e9")

    def test_implicit_is_never_taken_for_a_part(self):
        self.assertFalse(IMPLICIT)
        self.assertIsNot(IMPLICIT, None)

    def test_base_name(self):
        self.assertEqual(base_name("  Leg  (2).stl "), "Leg")
        self.assertEqual(base_name("DINO-01_Leg_2.STL"), "DINO-01_Leg")
        self.assertEqual(base_name("Part 2"), "Part 2")
        self.assertEqual(base_name("_2"), "_2")  # nothing left after the suffix: kept as it is
        self.assertEqual(without_extension("Leg-1.stl.STL"), "Leg-1")
        self.assertEqual(without_extension(".stl"), ".stl")
