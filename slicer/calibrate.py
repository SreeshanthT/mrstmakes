"""Spike (issue #152): slice sample lithophanes with OrcaSlicer and fit the instant-estimate formula.

Throwaway prototype, not production code. The production heightmap generator comes in its own issue.

    pip install numpy numpy-stl pillow scikit-image -e printer-bridge
    docker build -t msm-slicer slicer/
    python slicer/calibrate.py            # writes slicer/calibration.csv and prints the fit

Models are built with the production geometry (backend/apps/production/lithophane_geometry.py, docs/05
"Lithophane geometry") at its production pixel size, so volume and detail_mm are exactly what the store
computes. The panel is printed standing up (see README). The first spike run (0.25 mm per pixel, its own
heightmap code) is kept in calibration_spike_0.25mm.csv.
"""

from __future__ import annotations

import csv
import io
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image
from stl import mesh as stlmesh

from msm_bridge.slice_info import read_estimate

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from apps.production import lithophane_geometry as geo  # noqa: E402  (pure module, no Django needed)

HERE = Path(__file__).resolve().parent
PLA_DENSITY = 1.24  # g/cm3
LAYER = 0.12  # mm, process_lithophane.json
MIN_T, MAX_T, BORDER = 0.8, 3.0, 3.0  # mm
RES = 0.25  # mm per pixel in the calibration models


# ---------------------------------------------------------------- heightmap and mesh

def heightmap(img: Image.Image, width_mm: float, height_mm: float) -> np.ndarray:
    """Thickness in mm per pixel, border included, image cropped to the panel's aspect ratio."""
    img = img.convert("L")
    aspect = width_mm / height_mm
    w, h = img.size
    if w / h > aspect:
        nw = int(h * aspect)
        img = img.crop(((w - nw) // 2, 0, (w - nw) // 2 + nw, h))
    else:
        nh = int(w / aspect)
        img = img.crop((0, (h - nh) // 2, w, (h - nh) // 2 + nh))
    nx, ny = round(width_mm / RES), round(height_mm / RES)
    luma = np.asarray(img.resize((nx, ny), Image.Resampling.LANCZOS), dtype=np.float64) / 255.0
    t = MIN_T + (1.0 - luma) * (MAX_T - MIN_T)
    b = round(BORDER / RES)
    t[:b, :] = t[-b:, :] = t[:, :b] = t[:, -b:] = MAX_T
    return t


def detail_mm(t: np.ndarray) -> float:
    """Image detail: thickness change summed along every pixel row (mm).

    Printed standing up, each layer is a row of the picture and the walls follow the surface,
    so a busy picture means many short, slow moves. Smooth pictures print much faster than
    their weight suggests; this term carries that into the estimate.
    """
    return float(np.abs(np.diff(t, axis=1)).sum())


def panel_mesh(t: np.ndarray) -> stlmesh.Mesh:
    """Watertight mesh: top surface from the heightmap, flat bottom, side walls. Vertex per pixel."""
    ny, nx = t.shape
    xs = np.arange(nx) * RES
    ys = (ny - 1 - np.arange(ny)) * RES  # image row 0 is the top of the picture
    X, Y = np.meshgrid(xs, ys)
    top = np.stack([X, Y, t], axis=-1)
    bot = np.stack([X, Y, np.zeros_like(t)], axis=-1)

    def grid_tris(v, flip):
        a, b, c, d = v[:-1, :-1], v[:-1, 1:], v[1:, :-1], v[1:, 1:]
        t1 = np.stack([a, c, b], axis=-2) if not flip else np.stack([a, b, c], axis=-2)
        t2 = np.stack([b, c, d], axis=-2) if not flip else np.stack([b, d, c], axis=-2)
        return np.concatenate([t1.reshape(-1, 3, 3), t2.reshape(-1, 3, 3)])

    tris = [grid_tris(top, False), grid_tris(bot, True)]
    # perimeter, walking around the edge so walls face outwards
    ring = ([(0, i) for i in range(nx)] + [(j, nx - 1) for j in range(1, ny)]
            + [(ny - 1, i) for i in range(nx - 2, -1, -1)] + [(j, 0) for j in range(ny - 2, 0, -1)])
    ring.append(ring[0])
    walls = []
    for (j0, i0), (j1, i1) in zip(ring[:-1], ring[1:]):
        p0t, p1t, p0b, p1b = top[j0, i0], top[j1, i1], bot[j0, i0], bot[j1, i1]
        walls.append([p0b, p1t, p1b])
        walls.append([p0b, p0t, p1t])
    tris.append(np.array(walls))
    data = np.concatenate(tris)
    m = stlmesh.Mesh(np.zeros(len(data), dtype=stlmesh.Mesh.dtype))
    m.vectors = data
    m.update_normals()
    return m


def stand_up(m: stlmesh.Mesh) -> None:
    """Rotate so the panel stands on its bottom edge (thickness along Y, picture height along Z)."""
    m.rotate([1, 0, 0], np.radians(-90))
    m.update_normals()


# ---------------------------------------------------------------- slicing

def slice_stl(stl_path: Path, out_dir: Path) -> tuple[float, float, float, float]:
    """Slice in the container. Returns (minutes, grams, wall seconds, peak MiB)."""
    name = stl_path.name
    cmd = [
        "docker", "run", "--rm", "--memory=4g",
        "-v", f"{HERE / 'profiles'}:/profiles:ro",
        "-v", f"{stl_path.parent}:/work",
        "--entrypoint", "/usr/bin/time",
        "msm-slicer", "-v", "/opt/orca/AppRun",
        "--slice", "0", "--arrange", "1", "--orient", "0",
        "--load-settings", "/profiles/machine_a1_0.4.json;/profiles/process_lithophane.json",
        "--load-filaments", "/profiles/filament_pla.json",
        "--outputdir", "/work/out", "--export-3mf", "sliced.3mf", f"/work/{name}",
    ]
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    started = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, encoding="utf-8", errors="replace")
    wall = time.monotonic() - started
    peak = 0.0
    for line in proc.stderr.splitlines():
        if "Maximum resident set size" in line:
            peak = int(line.rsplit(":", 1)[1]) / 1024
    out = stl_path.parent / "out" / "sliced.3mf"
    if proc.returncode != 0 or not out.exists():
        tail = "\n".join((proc.stdout + proc.stderr).splitlines()[-15:])
        raise RuntimeError(f"slice failed ({proc.returncode}):\n{tail}")
    est = read_estimate(out.read_bytes())
    if est is None or est.minutes is None:
        raise RuntimeError("no estimate in the sliced file")
    out_dir.mkdir(parents=True, exist_ok=True)
    out.replace(out_dir / (stl_path.stem + ".gcode.3mf"))
    return float(est.minutes), sum(est.grams.values()), wall, peak


# ---------------------------------------------------------------- samples

def sample_images() -> list[tuple[str, Image.Image]]:
    from skimage import data

    photos = ["astronaut", "camera", "coffee", "chelsea", "rocket", "cat", "immunohistochemistry",
              "hubble_deep_field", "coins", "page", "retina", "moon"]
    out = []
    for name in photos:
        try:
            out.append((name, Image.fromarray(getattr(data, name)())))
        except Exception as exc:  # some samples need a download
            print(f"skip {name}: {exc}", file=sys.stderr)
    g = np.tile(np.linspace(0, 255, 512, dtype=np.uint8), (512, 1))
    out += [("white", Image.new("L", (512, 512), 255)), ("black", Image.new("L", (512, 512), 0)),
            ("gradient", Image.fromarray(g))]
    return out


SIZES = [(100, 150), (150, 200), (200, 250), (150, 100), (80, 80)]  # width x height, mm


def main() -> None:
    work = Path(tempfile.mkdtemp(prefix="litho-"))
    out_dir = HERE / "out"
    rows = []
    for k, (name, img) in enumerate(sample_images()):
        for w, h in (SIZES if name in ("astronaut", "gradient") else [SIZES[k % len(SIZES)]]):
            # the production geometry (backend/apps/production/lithophane_geometry.py), as the server builds it
            params = geo.LithophaneParams(width_mm=w, height_mm=h)
            buf = io.BytesIO()
            img.save(buf, "PNG")
            hm = geo.heightmap(buf.getvalue(), params, geo.DEFAULT_MM_PER_PX)
            stats = geo.stats(hm, params)
            volume, detail = stats["volume_mm3"], stats["detail_mm"]
            stl_path = work / f"{name}_{w}x{h}.stl"
            stl_path.write_bytes(geo.to_stl(hm, params, standing=True))
            triangles = (stl_path.stat().st_size - 84) // 50
            layers = math.ceil(h / LAYER)  # standing up: the picture height is the print height
            try:
                minutes, grams, wall, peak = slice_stl(stl_path, out_dir)
            except RuntimeError as exc:
                print(f"{stl_path.name}: {exc}", file=sys.stderr)
                continue
            finally:
                stl_path.unlink(missing_ok=True)  # up to ~150 MB each
            row = dict(sample=stl_path.stem, width_mm=w, height_mm=h, volume_cm3=round(volume / 1000, 3),
                       layers=round(layers), detail_mm=round(detail),
                       minutes=minutes, grams=round(grams, 2),
                       slice_s=round(wall, 1), peak_mib=round(peak), triangles=triangles)
            rows.append(row)
            print(row, flush=True)
    shutil.rmtree(work, ignore_errors=True)
    if not rows:
        sys.exit("no samples sliced")
    with open(HERE / "calibration.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    fit(rows)


def fit(rows: list[dict]) -> None:
    vol = np.array([r["volume_cm3"] for r in rows])
    grams = np.array([r["grams"] for r in rows])
    minutes = np.array([r["minutes"] for r in rows])
    layers = np.array([r["layers"] for r in rows])
    detail = np.array([r["detail_mm"] for r in rows])

    flow = float(np.sum(vol * PLA_DENSITY * grams) / np.sum((vol * PLA_DENSITY) ** 2))
    g_pred = vol * PLA_DENSITY * flow
    g_err = np.abs(g_pred - grams) / grams * 100

    print(f"\nflow = {flow:.4f}   grams error: mean {g_err.mean():.1f}% max {g_err.max():.1f}%")
    # the estimate only has the predicted grams, so the error is measured on those
    for label, cols in (("grams + layers", [layers]), ("grams + layers + detail", [layers, detail])):
        coef, *_ = np.linalg.lstsq(np.column_stack([np.ones_like(grams), grams, *cols]), minutes, rcond=None)
        pred = np.column_stack([np.ones_like(grams), g_pred, *cols]) @ coef
        err = np.abs(pred - minutes) / minutes * 100
        print(f"minutes ~ {label}: a, b, c[, d] = {np.round(coef, 5).tolist()}  "
              f"error: mean {err.mean():.1f}% max {err.max():.1f}%")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "fit":
        with open(HERE / "calibration.csv", encoding="utf-8") as f:
            fit([{k: float(v) if k != "sample" else v for k, v in r.items()} for r in csv.DictReader(f)])
    else:
        main()
