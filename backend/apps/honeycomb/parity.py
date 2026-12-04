"""Parity fixtures shared with the store's TypeScript cells (store/src/honeycomb/cells.ts; docs/honeycomb.md).

`python manage.py export_honeycomb_fixtures` rewrites apps/honeycomb/tests/fixtures/cells.json from the engine;
a backend test checks the engine still gives the file, and the store's parity test checks the browser does."""
from __future__ import annotations

import json
from pathlib import Path

from . import engine

FIXTURE = Path(__file__).resolve().parent / "tests" / "fixtures" / "cells.json"
REFERENCE = "apps/honeycomb/reference/prepared.png"  # relative to backend/
# (name, shape, art width, art height, frame, settings)
CASES = [
    ("rect portrait detail 1", "rect", 120, 150, 12, {"detail": 1}),
    ("rect portrait detail 5", "rect", 180, 225, 12, {"detail": 5}),
    ("rect landscape zoom and pan", "rect", 180, 225, 12,
     {"orient": "landscape", "detail": 4, "zoom": 1.6, "panx": 0.4, "pany": -0.7}),
    ("hexagon", "hexagon", 180, 208, 12, {"detail": 3}),
    ("circle", "circle", 200, 200, 12, {"detail": 4}),
    ("two-panel large", "rect", 228, 285, 12, {"detail": 2}),
    ("bright and contrasty", "rect", 120, 150, 12, {"detail": 4, "brightness": 0.4, "contrast": 2.2}),
    ("dark and flat", "hexagon", 180, 208, 12, {"detail": 5, "brightness": -0.4, "contrast": 0.8}),
]
FIRST = 40  # cells listed in full; the rest are checked by count and sums


def build() -> dict:
    from django.conf import settings
    from PIL import Image

    with Image.open(Path(settings.BASE_DIR) / REFERENCE) as image:
        prepared = image.copy()
    cases = []
    for name, shape, w, h, frame, raw in CASES:
        s = engine.clean_settings(raw)
        spec = engine.make_spec(shape, w, h, frame, s["orient"])
        cells = engine.make_cells(prepared, s, spec)
        cases.append({
            "name": name, "settings": s, "spec": spec,
            "count": len(cells),
            "first": [[c.x, c.y, c.ro, c.ri] for c in cells[:FIRST]],
            # the last cells are face cells (the subject grid comes second): they carry the tone rules
            "subject": [[c.x, c.y, c.ro, c.ri] for c in cells[-FIRST:]],
            "sums": {"x": sum(c.x for c in cells), "y": sum(c.y for c in cells), "ri": sum(c.ri for c in cells),
                     "solid": sum(1 for c in cells if c.ri == 0)},
            "stats": engine.cell_stats(cells, spec),
        })
    numbers = {"detail_cell": {str(k): v for k, v in engine.DETAIL_CELL.items()}, "min_wall": engine.MIN_WALL,
               "bg_wall": engine.BG_WALL, "gamma": engine.GAMMA, "dark_exp": engine.DARK_EXP}
    return {"image": "backend/" + REFERENCE, "engine": numbers, "cases": cases}


def write() -> Path:
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8")
    return FIXTURE
