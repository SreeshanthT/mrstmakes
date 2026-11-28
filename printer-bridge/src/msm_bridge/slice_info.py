"""Read the slicer's estimate from a Bambu .3mf (a zip): Metadata/slice_info.config holds, per plate,
the predicted print time in seconds, the grams of each filament slot, and the objects on the plate (one
`<object identify_id name skipped>` per piece, copies included), which the Ops core matches to parts."""
from __future__ import annotations

import io
import zipfile
import zlib
from dataclasses import dataclass, field
from xml.etree import ElementTree

SLICE_INFO = "Metadata/slice_info.config"
MAX_XML = 2 * 1024 * 1024
MAX_OBJECTS = 500
MAX_NAME = 255


@dataclass
class Estimate:
    minutes: int | None = None
    grams: dict[str, float] = field(default_factory=dict)
    objects: list[dict] = field(default_factory=list)  # [{"id", "name", "skipped"}] on the plate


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
    chosen, sure = plates[0], len(plates) == 1
    if plate is not None:
        for p in plates:
            if _meta(p).get("index") == str(plate):
                chosen, sure = p, True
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
    objects = []
    # objects count printed parts: never guess the plate for them (the time and grams fall back to plate 1)
    for obj in (chosen.findall("object") if sure else [])[:MAX_OBJECTS]:
        name = (obj.get("name") or "").strip()[:MAX_NAME]
        ident = (obj.get("identify_id") or "").strip()[:64]
        if name or ident:
            objects.append({"id": ident, "name": name, "skipped": (obj.get("skipped") or "").lower() == "true"})
    if minutes is None and not grams and not objects:
        return None
    return Estimate(minutes=minutes, grams=grams, objects=objects)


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
