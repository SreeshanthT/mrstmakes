"""Totals of a whole sliced Bambu .3mf, for a printed part of a bill of materials (#319). Kept apart from
slice_info.py, which is a byte-for-byte copy of the printer bridge's."""
from __future__ import annotations

import io
import zipfile
import zlib
from xml.etree import ElementTree

from .slice_info import MAX_XML, SLICE_INFO, _meta


def read_totals(data: bytes) -> tuple[int, float] | None:
    """(minutes, grams) of the whole file: every plate's time and every filament added up. None when no plate
    has both a time and filament (not sliced, or broken). For a part sliced on one or several plates (#319)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo(SLICE_INFO)
            if info.file_size > MAX_XML:
                return None
            root = ElementTree.fromstring(archive.read(info))
    except (zipfile.BadZipFile, KeyError, ElementTree.ParseError, OSError, zlib.error, EOFError,
            NotImplementedError, RuntimeError, ValueError):
        return None
    minutes, grams, counted = 0.0, 0.0, False
    for plate in root.findall("plate"):
        try:
            seconds = float(_meta(plate).get("prediction", ""))
        except ValueError:
            continue
        used = 0.0
        for f in plate.findall("filament"):
            try:
                value = float(f.get("used_g", ""))
            except ValueError:
                continue
            if value > 0 and value == value and value != float("inf"):
                used += value
        if seconds > 0 and seconds != float("inf") and used > 0:
            minutes, grams, counted = minutes + seconds / 60, grams + used, True
    return (max(1, round(minutes)), round(grams, 2)) if counted else None
