"""The engine still gives the parity fixtures the store's TypeScript cells are checked against (#248)."""
import json
import math

from django.test import SimpleTestCase

from apps.honeycomb import parity


class ParityFixtureTests(SimpleTestCase):
    def test_the_engine_gives_the_fixture(self):
        want = json.loads(parity.FIXTURE.read_text(encoding="utf-8"))
        got = parity.build()
        self.assertEqual(len(got["cases"]), len(want["cases"]))
        self.assertEqual(got["engine"], want["engine"])
        for g, w in zip(got["cases"], want["cases"]):
            with self.subTest(w["name"]):
                self.assertEqual((g["count"], g["stats"], g["sums"]["solid"]), (w["count"], w["stats"],
                                                                                 w["sums"]["solid"]),
                                 "the cell rules changed: run `manage.py export_honeycomb_fixtures` and port the "
                                 "change to web-shared/honeycomb/cells.ts")
                for key in ("x", "y", "ri"):
                    self.assertTrue(math.isclose(g["sums"][key], w["sums"][key], rel_tol=1e-9, abs_tol=1e-6))
                # what the browser reads from the file: the spec and settings, and the listed cells exactly
                self.assertEqual((g["spec"], g["settings"]), (w["spec"], w["settings"]))
                self.assertEqual((g["first"], g["subject"]), (w["first"], w["subject"]))


class LineParityFixtureTests(SimpleTestCase):
    def test_the_engine_gives_the_line_fixture(self):
        want = json.loads(parity.LINE_FIXTURE.read_text(encoding="utf-8"))
        got = parity.build_lines()
        self.assertEqual(got["engine"], want["engine"])
        self.assertEqual(len(got["cases"]), len(want["cases"]))
        for g, w in zip(got["cases"], want["cases"]):
            with self.subTest(w["name"]):
                self.assertEqual(g, w, "the line rules changed: run `manage.py export_honeycomb_fixtures` and port "
                                       "the change to web-shared/honeycomb/cells.ts")


class DuoParityFixtureTests(SimpleTestCase):
    def test_the_engine_gives_the_duo_fixture(self):
        want = json.loads(parity.DUO_FIXTURE.read_text(encoding="utf-8"))
        got = json.loads(json.dumps(parity.build_duo()))
        self.assertEqual(got["engine"], want["engine"])
        self.assertEqual(len(got["cases"]), len(want["cases"]))
        for g, w in zip(got["cases"], want["cases"]):
            with self.subTest(w["name"]):
                self.assertEqual(g, w, "the black & white rules changed: run `manage.py export_honeycomb_fixtures` "
                                       "and port the change to web-shared/honeycomb/cells.ts")
