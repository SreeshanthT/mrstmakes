"""Parity fixtures shared with the store's TypeScript cells (web-shared/honeycomb/cells.ts; docs/honeycomb.md).

`python manage.py export_honeycomb_fixtures` rewrites apps/honeycomb/tests/fixtures/cells.json from the engine;
a backend test checks the engine still gives the file, and the store's parity test checks the browser does."""
from __future__ import annotations

import json
from pathlib import Path

from . import engine

FIXTURE = Path(__file__).resolve().parent / "tests" / "fixtures" / "cells.json"
LINE_FIXTURE = Path(__file__).resolve().parent / "tests" / "fixtures" / "lines.json"
DUO_FIXTURE = Path(__file__).resolve().parent / "tests" / "fixtures" / "duo.json"
# black & white (#326, drawn in the store by #328): its cells and colour map from the inked reference
DUO_CASES = [
    ("duo portrait", "rect", 120, 150, 12, {"style": "duo"}),
    ("duo hexagon, more dark", "hexagon", 180, 208, 12, {"style": "duo", "dark": 0.55, "detail": 3}),
    ("duo landscape zoom", "rect", 180, 225, 12,
     {"style": "duo", "orient": "landscape", "zoom": 1.4, "panx": 0.3, "pany": -0.5, "contrast": 2.0}),
    ("duo circle, little dark", "circle", 200, 200, 12, {"style": "duo", "dark": 0.15, "brightness": 0.3}),
]
# the reference portrait with its line-art ink (engine.upgrade_prepared of prepared.png), so the browser reads the
# very ink the engine does (#310)
LINE_REFERENCE = "apps/honeycomb/reference/prepared_rgba.png"
LINE_CASES = [
    ("line portrait", "rect", 120, 150, 12, {"style": "line"}),
    ("line hexagon, more lines", "hexagon", 180, 208, 12, {"style": "line", "lines": 0.9, "mesh": 3.5}),
    ("line landscape zoom and weight", "rect", 180, 225, 12,
     {"style": "line", "orient": "landscape", "zoom": 1.5, "panx": -0.3, "pany": 0.4, "weight": 0.5, "lines": 0.4}),
    ("line two panels", "rect", 228, 285, 12, {"style": "line", "mesh": 6}),
    ("line circle, few lines", "circle", 200, 200, 12, {"style": "line", "lines": 0.1, "weight": 0.0}),
    ("line open mesh", "rect", 180, 225, 12, {"style": "line", "mesh": 9}),
    ("line widest mesh", "rect", 120, 150, 12, {"style": "line", "mesh": 11, "lines": 0.9}),
]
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


def build_lines() -> dict:
    """Line-art cases: the stroke mask on its grid (size, squares on, per-row and per-column counts) and the
    estimate's black_mm2, plus the mesh's stats, for the browser's lineMask, lineStats and meshCells."""
    from django.conf import settings
    from PIL import Image

    with Image.open(Path(settings.BASE_DIR) / LINE_REFERENCE) as image:
        prepared = image.copy()
    cases = []
    for name, shape, w, h, frame, raw in LINE_CASES:
        s = engine.clean_settings(raw)
        spec = engine.make_spec(shape, w, h, frame, s["orient"])
        mask = engine.line_mask(prepared, s, spec)
        cells = engine.mesh_cells(spec, s["mesh"])
        cases.append({"name": name, "settings": s, "spec": spec, "ny": int(mask.shape[0]), "nx": int(mask.shape[1]),
                      "on": int(mask.sum()), "rows": [int(v) for v in mask.sum(axis=1)],
                      "cols": [int(v) for v in mask.sum(axis=0)],
                      "black_mm2": engine.line_stats(mask, cells, spec)["black_mm2"],
                      # the smooth outline (#strokes as curves): its fine pixels, for the browser's smoothCount
                      "smooth_px": int(engine.smooth_raster(mask).sum()),
                      "mesh": engine.cell_stats(cells, spec)})
    numbers = {"line_step": engine.LINE_STEP, "line_grow": engine.LINE_GROW, "line_min_area": engine.LINE_MIN_AREA,
               "bg_wall": engine.BG_WALL, "smooth_kernel": list(engine.SMOOTH_KERNEL), "smooth_pad": engine.SMOOTH_PAD,
               "smooth_up": engine.SMOOTH_UP}
    return {"image": "backend/" + LINE_REFERENCE, "engine": numbers, "cases": cases}


def build_duo() -> dict:
    """Black & white cases: the cells (as for the honeycomb, with duo walls) and the colour map at COLOUR_PPM:
    its size, black and subject pixel counts, and black per row, for the browser's makeCells and colourMap."""
    from django.conf import settings
    from PIL import Image

    with Image.open(Path(settings.BASE_DIR) / LINE_REFERENCE) as image:
        prepared = image.copy()
    cases = []
    for name, shape, w, h, frame, raw in DUO_CASES:
        s = engine.clean_settings(raw)
        spec = engine.make_spec(shape, w, h, frame, s["orient"])
        cells = engine.make_cells(prepared, s, spec)
        black, subj = engine.colour_map(prepared, s, spec)
        cases.append({"name": name, "settings": s, "spec": spec, "count": len(cells),
                      "sums": {"x": sum(c.x for c in cells), "y": sum(c.y for c in cells),
                               "ri": sum(c.ri for c in cells), "solid": sum(1 for c in cells if c.ri == 0)},
                      "stats": engine.cell_stats(cells, spec),
                      "map": {"h": int(black.shape[0]), "w": int(black.shape[1]), "black": int(black.sum()),
                              "subject": int(subj.sum()), "rows": [int(v) for v in black.sum(axis=1)]}})
    numbers = {"detail_cell": {str(k): v for k, v in engine.DETAIL_CELL.items()}, "min_wall": engine.MIN_WALL,
               "bg_wall": engine.BG_WALL, "gamma": engine.GAMMA, "dark_exp": engine.DARK_EXP,
               "duo_wall": engine.DUO_WALL, "duo_bg_wall": engine.DUO_BG_WALL, "duo_solid_t": engine.DUO_SOLID_T,
               "duo_ink": engine.DUO_INK, "colour_ppm": engine.COLOUR_PPM}
    return {"image": "backend/" + LINE_REFERENCE, "engine": numbers, "cases": cases}


def write() -> Path:
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8")
    LINE_FIXTURE.write_text(json.dumps(build_lines(), indent=1) + "\n", encoding="utf-8")
    DUO_FIXTURE.write_text(json.dumps(build_duo(), indent=1) + "\n", encoding="utf-8")
    return FIXTURE
