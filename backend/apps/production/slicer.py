"""Slice an STL headless with a Bambu-family slicer CLI (OrcaSlicer or Bambu Studio; slicer/README.md).

Used by the store's quote worker. The slicer binary lives in the slicer image (SLICER_BIN,
SLICER_TIMEOUT_SECONDS); the settings come from slicer profile versions in the database (production/profiles.py).
"""
from __future__ import annotations

import io
import json
import os
import re
import signal
import subprocess
import tempfile
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from .slice_info import read_estimate

KINDS = ("machine", "process", "filament")
OUTPUT = "sliced.3mf"
LAYERS = re.compile(rb"^; total layer number: (\d+)", re.MULTILINE)


@dataclass(frozen=True)
class SliceResult:
    minutes: int
    grams: float  # all filament slots together
    layers: int | None
    gcode_3mf: bytes


class SliceFailed(Exception):
    """`reason` is for staff and logs only: it can hold server paths and slicer output, so a
    customer-facing caller shows its own generic message instead."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def slice_stl(stl_bytes: bytes, *, profiles: dict) -> SliceResult:
    """Slice one model on its own plate with `profiles`: {"machine", "process", "filament"} → a slicer profile
    version (anything with a `settings` dict). Raises SliceFailed with a reason for staff and logs."""
    binary = settings.SLICER_BIN
    if not binary:
        raise SliceFailed("No slicer is configured (SLICER_BIN).")
    missing = [kind for kind in KINDS if kind not in profiles]
    if missing:
        raise SliceFailed(f"No {', '.join(missing)} profile was given.")
    with tempfile.TemporaryDirectory(prefix="msm-slice-") as tmp:
        work = Path(tmp)
        model = work / "model.stl"
        model.write_bytes(stl_bytes)
        files = {}
        for kind in KINDS:
            files[kind] = work / f"{kind}.json"
            files[kind].write_text(json.dumps(profiles[kind].settings, indent=2), encoding="utf-8")
        out_dir = work / "out"
        cmd = [
            binary, "--slice", "0", "--arrange", "1", "--orient", "0",
            "--load-settings", f"{files['machine']};{files['process']}",
            "--load-filaments", str(files["filament"]),
            "--outputdir", str(out_dir), "--export-3mf", OUTPUT, str(model),
        ]
        try:
            proc = _run(cmd, cwd=work, timeout=settings.SLICER_TIMEOUT_SECONDS)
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


def _run(cmd: list[str], cwd: Path, timeout: int) -> subprocess.CompletedProcess:
    """Run the CLI in its own process group, so a timeout kills the slicer and not only its
    launcher (the image's AppRun starts it through wrapper scripts)."""
    posix = os.name == "posix"
    kwargs = {"start_new_session": True} if posix else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    with subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            if posix:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
            proc.kill()
            proc.communicate()
            raise
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def _layers(data: bytes) -> int | None:
    """The layer count from the G-code header (`; total layer number: N`), or None."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = [n for n in archive.namelist() if n.startswith("Metadata/plate_") and n.endswith(".gcode")]
            if not names:
                return None
            with archive.open(names[0]) as fh:
                head = fh.read(64 * 1024)
    except (zipfile.BadZipFile, OSError, KeyError, zlib.error, EOFError, NotImplementedError, RuntimeError,
            ValueError):
        return None  # layers are optional: an odd G-code entry must not fail the slice
    match = LAYERS.search(head)
    return int(match.group(1)) if match else None


def _tail(proc: subprocess.CompletedProcess, lines: int = 8) -> str:
    text = (proc.stdout or b"") + b"\n" + (proc.stderr or b"")
    kept = [line for line in text.decode("utf-8", "replace").splitlines() if line.strip()]
    return " | ".join(kept[-lines:])[:1000] or "no output"
