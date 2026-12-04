"""Spike (issue #243): slice honeycomb builds with the seeded Honeycomb profiles and fit the instant estimate.

Builds run on the host (pip install -r backend/requirements-honeycomb.txt); slicing runs in the msm-slicer
container, like slicer/calibrate.py:

    docker build -t msm-slicer slicer/
    python slicer/calibrate_honeycomb.py        # writes slicer/calibration_honeycomb.csv and prints the fit

The estimate (docs/honeycomb.md "Instant estimate") uses engine.cell_stats, which the browser computes the same
way from its cells:
    grams   = k_lattice x lattice_mm2 x LATTICE_T/1000 + k_frame x frame_mm2 x (FRAME_T - LATTICE_T)/1000
    minutes = a + b x grams + c x wall_mm
"""
from __future__ import annotations

import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "backend"
sys.path.insert(0, str(BACKEND))
from apps.honeycomb import engine  # noqa: E402  (no Django needed)
from apps.production.slice_info import read_estimate  # noqa: E402

PRESETS = BACKEND / "apps" / "production" / "slicer_profiles"
HONEYCOMB_PROCESS = {  # the seeded "Honeycomb 0.20 mm" overrides (production 0020_seed_honeycomb_profiles)
    "wall_generator": "arachne", "detect_thin_wall": "1", "sparse_infill_pattern": "gyroid",
    "reduce_crossing_wall": "1", "initial_layer_line_width": "0.42", "elefant_foot_compensation": "0.15",
    "outer_wall_speed": ["70"], "inner_wall_speed": ["120"], "initial_layer_speed": ["30"],
}
MATTE_BLACK = {"nozzle_temperature": ["215"], "nozzle_temperature_initial_layer": ["215"],
               "hot_plate_temp": ["60"], "hot_plate_temp_initial_layer": ["60"],
               "fan_min_speed": ["100"], "fan_max_speed": ["100"]}

# (name, shape, art width, art height, frame) as the six default sizes
SIZES = [("small", "rect", 120, 150, 12), ("medium", "rect", 180, 225, 12), ("large", "rect", 228, 285, 12),
         ("hexagon", "hexagon", 180, 208, 12), ("circle", "circle", 200, 200, 12), ("oval", "circle", 170, 210, 12)]


def synthetic(two=False):
    im = Image.new("RGB", (600, 750), (180, 200, 170))
    mask = Image.new("L", im.size, 0)
    d, m = ImageDraw.Draw(im), ImageDraw.Draw(mask)
    heads = [(300, 1.0)] if not two else [(190, 0.8), (410, 0.8)]
    for cx, s in heads:
        body = (cx - 150 * s, 520, cx + 150 * s, 900)
        head = (cx - 110 * s, 140, cx + 110 * s, 440)
        d.ellipse(body, fill=(40, 40, 60)); m.ellipse(body, fill=255)
        d.ellipse(head, fill=(200, 160, 130)); m.ellipse(head, fill=255)
        d.ellipse((cx - 110 * s, 110, cx + 110 * s, 260), fill=(30, 25, 20))
        for ex in (cx - 50 * s, cx + 50 * s):
            d.ellipse((ex - 20 * s, 280, ex + 20 * s, 300), fill=(20, 20, 20))
        d.arc((cx - 50 * s, 330, cx + 50 * s, 400), 20, 160, fill=(60, 20, 20), width=8)
    cut = im.convert("RGBA")
    cut.putalpha(mask)
    return engine.prepare(im, cutout=cut)


def portrait():
    photo = Image.open(BACKEND / "apps" / "store" / "fixtures" / "sample.jpg")
    return engine.prepare(photo)  # rembg with u2net_human_seg (downloads the model once)


def builds():
    """About 20 builds: every size and orientation, detail 1-5, three pictures."""
    pics = {"one": synthetic(), "two": synthetic(two=True), "photo": portrait()}
    plan = []
    for i, (name, shape, w, h, f) in enumerate(SIZES):
        for orient in ("portrait", "landscape"):
            if shape == "circle" and w == h and orient == "landscape":
                continue
            pic = ("one", "two", "photo")[(i + (orient == "landscape")) % 3]
            detail = 1 + (i * 2 + (orient == "landscape")) % 5
            plan.append((f"{name}-{orient}-d{detail}-{pic}", pics[pic], engine.make_spec(shape, w, h, f, orient),
                         detail))
    for detail in (1, 3, 5):  # the same builds at three details
        plan.append((f"medium-portrait-d{detail}-photo-sweep", pics["photo"],
                     engine.make_spec("rect", 180, 225, 12, "portrait"), detail))
        plan.append((f"hexagon-portrait-d{detail}-one-sweep", pics["one"],
                     engine.make_spec("hexagon", 180, 208, 12, "portrait"), detail))
    return plan


def merged(base, overrides):
    data = json.loads((PRESETS / base).read_text(encoding="utf-8"))
    data.update(overrides)
    return data


def main():
    work = Path(tempfile.mkdtemp(prefix="honeycomb-"))
    (work / "profiles").mkdir()
    for name, base, over in (("machine.json", "machine_a1_0.4.json", {}),
                             ("process.json", "process_standard_0.20.json", HONEYCOMB_PROCESS),
                             ("filament.json", "filament_pla_matte.json", MATTE_BLACK)):
        (work / "profiles" / name).write_text(json.dumps(merged(base, over), indent=2), encoding="utf-8")
    rows, jobs = [], []
    for name, la, spec, detail in builds():
        s = engine.clean_settings({"detail": detail, "orient": spec["orient"]})
        cells = engine.make_cells(la, s, spec)
        stats = engine.cell_stats(cells, spec)
        parts, _, build = engine.build_parts(la, s, spec, name)
        for part, stl in parts.items():
            (work / part).write_bytes(stl)
            jobs.append(part)
        rows.append({"build": name, "panels": spec["panels"], "detail": detail, **stats,
                     "parts": list(parts), "solid_cm3": round(sum(p["volume_cm3"] for p in build["parts"].values()), 1)})
        print(f"built {name}: {len(parts)} part(s), {stats}")
    script = "for f in /w/*.stl; do n=$(basename \"$f\" .stl); mkdir -p /w/out/$n; " \
             "/opt/orca/AppRun --slice 0 --arrange 1 --orient 0 " \
             "--load-settings \"/w/profiles/machine.json;/w/profiles/process.json\" " \
             "--load-filaments /w/profiles/filament.json --outputdir /w/out/$n --export-3mf sliced.3mf \"$f\" " \
             ">/w/out-$n.log 2>&1 || echo FAILED $n; done\n"
    (work / "slice.sh").write_text(script, encoding="utf-8", newline="\n")
    started = time.time()
    subprocess.run(["docker", "run", "--rm", "-v", f"{work}:/w", "--entrypoint", "sh", "msm-slicer", "/w/slice.sh"],
                   check=True, env={**os.environ, "MSYS_NO_PATHCONV": "1"})
    print(f"sliced {len(jobs)} parts in {time.time() - started:.0f} s")
    for row in rows:
        minutes = grams = 0.0
        for part in row["parts"]:
            n = Path(part).stem
            est = read_estimate((work / "out" / n / "sliced.3mf").read_bytes())
            copies = 2 if n.endswith("_joiner_x2") else 1
            minutes += est.minutes * copies
            grams += sum(est.grams.values()) * copies
        row.update(minutes=round(minutes), grams=round(grams, 2))
    fields = ["build", "panels", "detail", "cells", "lattice_mm2", "frame_mm2", "wall_mm", "solid_cm3", "minutes",
              "grams"]
    with open(HERE / "calibration_honeycomb.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    fit(rows)
    if os.environ.get("KEEP_WORK"):
        print(f"work folder kept: {work}")
    else:
        shutil.rmtree(work, ignore_errors=True)


def fit(rows):
    lat = np.array([r["lattice_mm2"] * engine.LATTICE_T / 1000 for r in rows])  # cm3
    frm = np.array([r["frame_mm2"] * (engine.FRAME_T - engine.LATTICE_T) / 1000 for r in rows])
    grams = np.array([r["grams"] for r in rows])
    minutes = np.array([r["minutes"] for r in rows], dtype=float)
    wall = np.array([r["wall_mm"] for r in rows])
    (kl, kf), *_ = np.linalg.lstsq(np.column_stack([lat, frm]), grams, rcond=None)
    g_pred = kl * lat + kf * frm
    coef, *_ = np.linalg.lstsq(np.column_stack([np.ones_like(grams), grams, wall]), minutes, rcond=None)
    m_pred = np.column_stack([np.ones_like(grams), g_pred, wall]) @ coef
    g_err = np.abs(g_pred - grams) / grams * 100
    m_err = np.abs(m_pred - minutes) / minutes * 100
    print(f"grams = {kl:.5f} x lattice_cm3 + {kf:.5f} x frame_cm3: error mean {g_err.mean():.1f}% max {g_err.max():.1f}%")
    print(f"minutes = {coef[0]:.4f} + {coef[1]:.5f} x grams + {coef[2]:.6f} x wall_mm: "
          f"error mean {m_err.mean():.1f}% max {m_err.max():.1f}%")
    print(json.dumps({"honeycomb_grams_lattice": round(kl, 6), "honeycomb_grams_frame": round(kf, 6),
                      "honeycomb_minutes_a": round(coef[0], 6), "honeycomb_minutes_b": round(coef[1], 6),
                      "honeycomb_minutes_c": round(coef[2], 6)}))


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--fit":
        with open(HERE / "calibration_honeycomb.csv", encoding="utf-8") as fh:
            fit([{k: float(v) if k not in ("build",) else v for k, v in r.items()} for r in csv.DictReader(fh)])
    else:
        main()
