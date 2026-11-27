"""Read the slicer's estimate from a Bambu .3mf (a zip): Metadata/slice_info.config holds, per plate,
the predicted print time in seconds and the grams of each filament slot."""
from __future__ import annotations

import io
import zipfile
import zlib
from dataclasses import dataclass, field
from xml.etree import ElementTree

SLICE_INFO = "Metadata/slice_info.config"
MAX_XML = 2 * 1024 * 1024


@dataclass
class Estimate:
    minutes: int | None = None
    grams: dict[str, float] = field(default_factory=dict)


def read_estimate(data: bytes, plate: int | None = None) -> Estimate | None:
    """The estimate for `plate` (or the first plate), or None when the file has none.

    The grams are keyed by the slicer's filament number (`<filament id>`), the project's filament,
    not the AMS tray it is loaded from; the batch's Start maps each filament number to a spool."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo(SLICE_INFO)
            if info.file_size > MAX_XML:
                return None
            root = ElementTree.fromstring(archive.read(info))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, OSError, zlib.error, EOFError,
            NotImplementedError, RuntimeError, ValueError):
        return None  # broken, encrypted or unusual file: no estimate
    plates = root.findall("plate")
    if not plates:
        return None
    chosen = plates[0]
    if plate is not None:
        for p in plates:
            if _meta(p).get("index") == str(plate):
                chosen = p
                break
    meta = _meta(chosen)
    minutes = None
    try:
        seconds = float(meta.get("prediction", ""))
        minutes = max(1, round(seconds / 60))
    except ValueError:
        pass
    grams: dict[str, float] = {}
    for f in chosen.findall("filament"):
        slot, used = f.get("id"), f.get("used_g")
        try:
            if slot and used is not None and float(used) > 0:
                grams[slot] = round(float(used), 2)
        except ValueError:
            continue
    if minutes is None and not grams:
        return None
    return Estimate(minutes=minutes, grams=grams)


def _meta(element) -> dict[str, str]:
    return {m.get("key", ""): m.get("value", "") for m in element.findall("metadata")}


def plate_from_gcode_file(path: str) -> int | None:
    """'/data/Metadata/plate_2.gcode' -> 2."""
    name = path.rsplit("/", 1)[-1]
    if name.startswith("plate_") and name.endswith(".gcode"):
        try:
            return int(name[len("plate_"):-len(".gcode")])
        except ValueError:
            return None
    return None
