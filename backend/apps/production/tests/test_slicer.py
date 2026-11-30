"""Slicer runner (production/slicer.py; #154). The real slicer runs only when SLICER_BIN is set."""
import io
import os
import subprocess
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import SimpleTestCase, override_settings

from apps.production import lithophane_geometry as geo
from apps.production import slicer
from apps.production.slicer import SliceFailed

REPO = Path(settings.BASE_DIR).parent
FIXTURES = Path(__file__).parent / "fixtures" / "lithophane"

SLICE_INFO = """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <plate>
    <metadata key="index" value="1"/>
    <metadata key="prediction" value="{seconds}"/>
    <object identify_id="14" name="model.stl" skipped="false" />
    <filament id="1" type="PLA" used_g="{grams}"/>
  </plate>
</config>
"""


def sliced_3mf(seconds="14820", grams="36.83", gcode=b"; HEADER_BLOCK_START\n; total layer number: 1250\n") -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        if seconds is not None:
            z.writestr("Metadata/slice_info.config", SLICE_INFO.format(seconds=seconds, grams=grams))
        if gcode is not None:
            z.writestr("Metadata/plate_1.gcode", gcode)
    return out.getvalue()


def fake_run(data=None, returncode=0, stderr=b""):
    """A stand-in for subprocess.run that writes `data` where the CLI would."""
    def run(cmd, **kwargs):
        out_dir = Path(cmd[cmd.index("--outputdir") + 1])
        if data is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / cmd[cmd.index("--export-3mf") + 1]).write_bytes(data)
        return subprocess.CompletedProcess(cmd, returncode, stdout=b"", stderr=stderr)
    return run


@override_settings(SLICER_BIN="/opt/orca/AppRun", SLICER_PROFILES_DIR="/profiles", SLICER_TIMEOUT_SECONDS=42)
class SliceStlTests(SimpleTestCase):
    def test_success_reads_minutes_grams_layers_and_keeps_the_file(self):
        data = sliced_3mf()
        with mock.patch.object(slicer.subprocess, "run", side_effect=fake_run(data)) as run:
            result = slicer.slice_stl(b"solid model")
        self.assertEqual((result.minutes, result.grams, result.layers), (247, 36.83, 1250))
        self.assertEqual(result.gcode_3mf, data)
        cmd, kwargs = run.call_args.args[0], run.call_args.kwargs
        self.assertEqual(cmd[0], "/opt/orca/AppRun")
        self.assertIn("--slice", cmd)
        self.assertIn(f"{Path('/profiles') / 'machine_a1_0.4.json'};{Path('/profiles') / 'process_lithophane.json'}",
                      cmd)
        self.assertEqual(kwargs["timeout"], 42)

    def test_missing_layer_line_still_slices(self):
        with mock.patch.object(slicer.subprocess, "run", side_effect=fake_run(sliced_3mf(gcode=b"G28\n"))):
            self.assertIsNone(slicer.slice_stl(b"x").layers)

    def test_timeout_fails(self):
        boom = subprocess.TimeoutExpired(cmd="slicer", timeout=42)
        with mock.patch.object(slicer.subprocess, "run", side_effect=boom), self.assertRaises(SliceFailed) as ctx:
            slicer.slice_stl(b"x")
        self.assertIn("42 s", ctx.exception.reason)

    def test_non_zero_exit_fails_with_the_output_tail(self):
        run = fake_run(returncode=239, stderr=b"run found error, return -17, exit...\n")
        with mock.patch.object(slicer.subprocess, "run", side_effect=run), self.assertRaises(SliceFailed) as ctx:
            slicer.slice_stl(b"x")
        self.assertIn("239", ctx.exception.reason)
        self.assertIn("return -17", ctx.exception.reason)

    def test_no_output_file_fails(self):
        with mock.patch.object(slicer.subprocess, "run", side_effect=fake_run(None)), \
                self.assertRaises(SliceFailed):
            slicer.slice_stl(b"x")

    def test_file_without_an_estimate_fails(self):
        for data in (sliced_3mf(seconds=None), sliced_3mf(seconds="", grams="0"), b"not a zip"):
            with self.subTest(len(data)), \
                    mock.patch.object(slicer.subprocess, "run", side_effect=fake_run(data)), \
                    self.assertRaises(SliceFailed):
                slicer.slice_stl(b"x")

    def test_binary_that_cannot_start_fails(self):
        with mock.patch.object(slicer.subprocess, "run", side_effect=FileNotFoundError("no such file")), \
                self.assertRaises(SliceFailed):
            slicer.slice_stl(b"x")

    @override_settings(SLICER_BIN="")
    def test_no_slicer_configured_fails(self):
        with self.assertRaises(SliceFailed) as ctx:
            slicer.slice_stl(b"x")
        self.assertIn("SLICER_BIN", ctx.exception.reason)


class VendoredSliceInfoTests(SimpleTestCase):
    def test_backend_copy_is_identical_to_the_bridge(self):
        bridge = REPO / "printer-bridge" / "src" / "msm_bridge" / "slice_info.py"
        backend = Path(slicer.__file__).with_name("slice_info.py")
        self.assertEqual(backend.read_bytes().replace(b"\r\n", b"\n"), bridge.read_bytes().replace(b"\r\n", b"\n"),
                         "production/slice_info.py drifted from printer-bridge; copy the bridge file over it")


@unittest.skipUnless(os.environ.get("SLICER_BIN"), "set SLICER_BIN to slice for real (slicer/README.md)")
class RealSlicerTests(SimpleTestCase):
    def test_a_small_lithophane_slices(self):
        p = geo.LithophaneParams(width_mm=40, height_mm=40)
        stl = geo.to_stl(geo.heightmap((FIXTURES / "rings.png").read_bytes(), p), p, standing=True)
        with override_settings(SLICER_BIN=os.environ["SLICER_BIN"]):
            result = slicer.slice_stl(stl)
        self.assertGreater(result.minutes, 10)
        self.assertGreater(result.grams, 2)
        self.assertGreater(result.layers or 0, 300)  # 40 mm standing at 0.12 mm
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(result.gcode_3mf)))
