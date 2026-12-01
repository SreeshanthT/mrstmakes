"""Lithophane geometry: photo -> heightmap -> stats and a watertight STL (docs/05 "Lithophane geometry").

Pure functions, no database. The store's browser preview implements the same spec in TypeScript; the
shared fixtures in tests/fixtures/lithophane/ keep the two within 1 % of each other.
"""
from __future__ import annotations

import io
import math
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps
from stl import mesh as stlmesh

DEFAULT_MM_PER_PX = 0.4  # the nozzle width; finer only slows slicing (slicer/README.md)
MAX_PIXELS = 40_000_000  # refuse bigger photos before decoding them fully
MAX_SIDE_MM = 256.0  # the A1's build volume
MAX_VERTICES = 4_000_000  # keeps the mesh (and the slice) to a sane size


class GeometryError(ValueError):
    """The image cannot be turned into a lithophane (unreadable, too large, bad parameters)."""


@dataclass(frozen=True)
class LithophaneParams:
    width_mm: float
    height_mm: float
    min_mm: float = 0.8
    max_mm: float = 3.0
    border_mm: float = 3.0
    brightness: float = 0.0  # added to luma (0..1 scale), -1..1
    contrast: float = 1.0  # luma scaled around 0.5, > 0

    def validate(self) -> None:
        values = (self.width_mm, self.height_mm, self.min_mm, self.max_mm, self.border_mm,
                  self.brightness, self.contrast)
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
            raise GeometryError("Every parameter must be a finite number.")
        if not (0 < self.width_mm <= MAX_SIDE_MM and 0 < self.height_mm <= MAX_SIDE_MM):
            raise GeometryError(f"Width and height must be between 0 and {MAX_SIDE_MM:g} mm.")
        if not (0 < self.min_mm < self.max_mm):
            raise GeometryError("Thickness must satisfy 0 < min < max.")
        if self.border_mm < 0 or 2 * self.border_mm >= min(self.width_mm, self.height_mm):
            raise GeometryError("The border must leave room for the picture.")
        if not (-1 <= self.brightness <= 1) or not (0 < self.contrast <= 4):
            raise GeometryError("Brightness must be -1..1 and contrast 0..4.")


def round_half_up(x: float) -> int:
    """floor(x + 0.5): the spec's rounding, the same as JavaScript's Math.round (Python's round()
    sends .5 to the even number, which would give the browser a different grid on exact ties)."""
    return int(math.floor(x + 0.5))


def grid_size(params: LithophaneParams, mm_per_px: float) -> tuple[int, int]:
    """Cells across and down; the vertex grid is one larger each way."""
    if not (isinstance(mm_per_px, (int, float)) and math.isfinite(mm_per_px) and mm_per_px > 0):
        raise GeometryError("mm_per_px must be a positive number.")
    nx = max(2, round_half_up(params.width_mm / mm_per_px))
    ny = max(2, round_half_up(params.height_mm / mm_per_px))
    if (nx + 1) * (ny + 1) > MAX_VERTICES:
        raise GeometryError("The pixel size is too fine for this panel.")
    return nx, ny


def heightmap(image_bytes: bytes, params: LithophaneParams, mm_per_px: float = DEFAULT_MM_PER_PX) -> np.ndarray:
    """Thickness in mm at each vertex, shape (ny+1, nx+1); row 0 is the top of the picture."""
    params.validate()
    nx, ny = grid_size(params, mm_per_px)
    img = _open(image_bytes)
    img = _crop_to_aspect(img, params.width_mm / params.height_mm)
    luma = np.asarray(_to_gray(img).resize((nx + 1, ny + 1), Image.Resampling.LANCZOS),
                      dtype=np.float64) / 255.0
    luma = np.clip((luma - 0.5) * params.contrast + 0.5 + params.brightness, 0.0, 1.0)
    t = params.min_mm + (1.0 - luma) * (params.max_mm - params.min_mm)
    bx = round_half_up(params.border_mm / (params.width_mm / nx))
    by = round_half_up(params.border_mm / (params.height_mm / ny))
    if bx > 0:
        t[:, :bx + 1] = params.max_mm
        t[:, nx - bx:] = params.max_mm
    if by > 0:
        t[:by + 1, :] = params.max_mm
        t[ny - by:, :] = params.max_mm
    return t


def stats(hm: np.ndarray, params: LithophaneParams) -> dict:
    """Volume (exactly the STL's), thickest point, footprint and the image-detail term."""
    ny, nx = hm.shape[0] - 1, hm.shape[1] - 1
    cell = (params.width_mm / nx) * (params.height_mm / ny)
    a, b, c, d = hm[:-1, :-1], hm[:-1, 1:], hm[1:, :-1], hm[1:, 1:]
    # each cell is two triangles (a, c, b) and (b, c, d); a prism over a triangle holds area x mean height
    volume = float(((a + b + c) / 3 + (b + c + d) / 3).sum() * cell / 2)
    return {
        "volume_mm3": round(volume, 3),
        "max_thickness": round(float(hm.max()), 3),
        "footprint": [params.width_mm, params.height_mm],
        "detail_mm": round(float(np.abs(np.diff(hm, axis=1)).sum()), 3),
    }


def to_stl(hm: np.ndarray, params: LithophaneParams, standing: bool = False) -> bytes:
    """Binary STL of the panel: relief on top (+Z), flat back at Z=0, walls around.

    Seen from the relief side the picture reads the right way round. `standing=True` rotates it to
    stand on its bottom edge (picture height along +Z, relief facing -Y), the way it is printed.
    """
    ny, nx = hm.shape[0] - 1, hm.shape[1] - 1
    xs = np.arange(nx + 1) * (params.width_mm / nx)
    ys = (ny - np.arange(ny + 1)) * (params.height_mm / ny)  # row 0 (top of the picture) at the far edge
    X, Y = np.meshgrid(xs, ys)
    top = np.stack([X, Y, hm], axis=-1)
    bot = np.stack([X, Y, np.zeros_like(hm)], axis=-1)

    def surface(v: np.ndarray, up: bool) -> np.ndarray:
        a, b, c, d = v[:-1, :-1], v[:-1, 1:], v[1:, :-1], v[1:, 1:]
        t1 = np.stack([a, c, b] if up else [a, b, c], axis=-2)
        t2 = np.stack([b, c, d] if up else [b, d, c], axis=-2)
        return np.concatenate([t1.reshape(-1, 3, 3), t2.reshape(-1, 3, 3)])

    # the outline, walked so every wall faces outwards
    ring = ([(0, i) for i in range(nx + 1)] + [(j, nx) for j in range(1, ny + 1)]
            + [(ny, i) for i in range(nx - 1, -1, -1)] + [(j, 0) for j in range(ny - 1, -1, -1)])
    rj, ri = np.array(ring).T
    p0t, p0b = top[rj[:-1], ri[:-1]], bot[rj[:-1], ri[:-1]]
    p1t, p1b = top[rj[1:], ri[1:]], bot[rj[1:], ri[1:]]
    walls = np.concatenate([np.stack([p0b, p1t, p1b], axis=1), np.stack([p0b, p0t, p1t], axis=1)])

    data = np.concatenate([surface(top, True), surface(bot, False), walls])
    m = stlmesh.Mesh(np.zeros(len(data), dtype=stlmesh.Mesh.dtype))
    m.vectors = data
    if standing:
        m.rotate([1, 0, 0], np.radians(-90))  # numpy-stl rotates clockwise for a positive angle
        m.translate([0, 0, -m.vectors[:, :, 2].min()])
    m.update_normals()
    out = io.BytesIO()
    m.save("lithophane.stl", fh=out, mode=stlmesh.stl.Mode.BINARY)
    return out.getvalue()


def _open(image_bytes: bytes) -> Image.Image:
    try:
        img = Image.open(io.BytesIO(image_bytes))
        if img.width * img.height > MAX_PIXELS:
            raise GeometryError("The photo is too large.")
        img.load()
        return ImageOps.exif_transpose(img)
    except GeometryError:
        raise
    except Exception as exc:  # decoders raise many kinds (OSError, SyntaxError, struct.error, ...)
        raise GeometryError("The photo cannot be read.") from exc


def _to_gray(img: Image.Image) -> Image.Image:
    """8-bit grayscale. Transparent areas count as white (no plastic needed there), and 16-bit
    photos are scaled down, not clipped, as a browser canvas does."""
    if img.mode in ("I;16", "I;16L", "I;16B", "I;16N", "I"):
        a = np.asarray(img, dtype=np.float64) / 257.0
        return Image.fromarray(np.clip(np.rint(a), 0, 255).astype(np.uint8))  # 2-D uint8 is mode L
    if img.mode == "F":
        raise GeometryError("Floating-point images are not supported.")
    if img.mode in ("RGBA", "LA", "PA", "RGBa", "La") or "transparency" in img.info:
        rgba = img.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(white, rgba)
    return img.convert("L")


def _crop_to_aspect(img: Image.Image, aspect: float) -> Image.Image:
    w, h = img.size
    if w / h > aspect:
        nw = max(1, round_half_up(h * aspect))
        left = (w - nw) // 2
        return img.crop((left, 0, left + nw, h))
    nh = max(1, round_half_up(w / aspect))
    top = (h - nh) // 2
    return img.crop((0, top, w, top + nh))
