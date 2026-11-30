"""Slice an STL headless with a Bambu-family slicer CLI (OrcaSlicer or Bambu Studio; slicer/README.md).

Used by the store's quote worker. The slicer binary and its profiles live in the slicer image; settings:
SLICER_BIN, SLICER_PROFILES_DIR, SLICER_TIMEOUT_SECONDS.
"""
from __future__ import annotations

import io
import re
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from .slice_info import read_estimate

MACHINE = "machine_a1_0.4.json"
PROCESS = "process_lithophane.json"
FILAMENT = "filament_pla.json"
OUTPUT = "sliced.3mf"
LAYERS = re.compile(rb"^; total layer number: (\d+)", re.MULTILINE)


@dataclass(frozen=True)
class SliceResult:
    minutes: int
    grams: float  # all filament slots together
    layers: int | None
    gcode_3mf: bytes


class SliceFailed(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def slice_stl(stl_bytes: bytes) -> SliceResult:
    """Slice one model on its own plate. Raises SliceFailed with a reason staff can read."""
    binary = settings.SLICER_BIN
    if not binary:
        raise SliceFailed("No slicer is configured (SLICER_BIN).")
    profiles = Path(settings.SLICER_PROFILES_DIR)
    with tempfile.TemporaryDirectory(prefix="msm-slice-") as tmp:
        work = Path(tmp)
        model = work / "model.stl"
        model.write_bytes(stl_bytes)
        out_dir = work / "out"
        cmd = [
            binary, "--slice", "0", "--arrange", "1", "--orient", "0",
            "--load-settings", f"{profiles / MACHINE};{profiles / PROCESS}",
            "--load-filaments", str(profiles / FILAMENT),
            "--outputdir", str(out_dir), "--export-3mf", OUTPUT, str(model),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=settings.SLICER_TIMEOUT_SECONDS,
                                  cwd=work, check=False)
        except subprocess.TimeoutExpired as exc:
            raise SliceFailed(f"The slicer took longer than {settings.SLICER_TIMEOUT_SECONDS} s.") from exc
        except OSError as exc:
            raise SliceFailed(f"The slicer could not start: {exc}") from exc
        if proc.returncode != 0:
            raise SliceFailed(f"The slicer stopped with code {proc.returncode}: {_tail(proc)}")
        sliced = out_dir / OUTPUT
        if not sliced.is_file():
            raise SliceFailed(f"The slicer wrote no file: {_tail(proc)}")
        data = sliced.read_bytes()
    estimate = read_estimate(data)
    if estimate is None or estimate.minutes is None or not estimate.grams:
        raise SliceFailed("The sliced file has no time or filament estimate.")
    return SliceResult(minutes=estimate.minutes, grams=round(sum(estimate.grams.values()), 2),
                       layers=_layers(data), gcode_3mf=data)


def _layers(data: bytes) -> int | None:
    """The layer count from the G-code header (`; total layer number: N`), or None."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n for n in archive.namelist() if n.startswith("Metadata/plate_") and n.endswith(".gcode")]
            if not names:
                return None
            with archive.open(names[0]) as fh:
                head = fh.read(64 * 1024)
    except (zipfile.BadZipFile, OSError, KeyError):
        return None
    match = LAYERS.search(head)
    return int(match.group(1)) if match else None


def _tail(proc: subprocess.CompletedProcess, lines: int = 8) -> str:
    text = (proc.stdout or b"") + b"\n" + (proc.stderr or b"")
    kept = [line for line in text.decode("utf-8", "replace").splitlines() if line.strip()]
    return " | ".join(kept[-lines:])[:1000] or "no output"
