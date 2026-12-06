"""Honeycomb wall-art engine.

Copied from the old honeycomb app (studio/engine.py; #242). No Django imports: only numpy and PIL at module
level, so the API can call make_spec / spec_problem / clean_settings; opencv, rembg, shapely, manifold3d and
trimesh are imported inside the steps that need them, which run on the honeycomb worker.

One pipeline shared by the live browser preview (the store's TypeScript port of honeycomb.js)
and the server-side final render / STL build. Keep the two in sync: any change
to the cell rules here must be mirrored in the browser.

The art is a single black lattice (frame + honeycomb) that hangs directly on a
white wall. Every cell keeps a wall, so the whole piece is one connected part.
"""
from __future__ import annotations

import io
import math
import zipfile
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

R3 = math.sqrt(3)
C30 = math.cos(math.pi / 6)

# Thickness of the printed parts (mm). The front face prints on the bed.
LATTICE_T = 2.5     # honeycomb thickness
FRAME_T = 6.0       # frame depth, gives a small gap from the wall
MIN_WALL = 0.4      # per cell side -> 0.8 mm shared wall (two 0.4 mm lines)
BG_WALL = 0.45      # background grid, per side -> 0.9 mm shared wall
GAMMA = 0.75
DARK_EXP = 1.5

# Detail level -> subject cell size across flats (mm). Background cells are 3x.
DETAIL_CELL = {1: 4.5, 2: 4.0, 3: 3.5, 4: 3.0, 5: 2.75}

SHAPES = ("rect", "hexagon", "circle")
ORIENTS = ("portrait", "landscape")
BED = 254.0          # largest part side for the A1 (256 mm bed, 1 mm margin each side)
MAX_LONG = 2 * BED   # two panels at most


def _ellipse(cx, cy, rx, ry, n=144):
    return [(cx + rx * math.cos(2 * math.pi * i / n), cy + ry * math.sin(2 * math.pi * i / n)) for i in range(n)]


def _art_poly(shape, w, h):
    """Art outline in mm, origin top-left, y down. Hexagon: pointy-top when tall, flat-top when wide."""
    if shape == "hexagon":
        if h >= w:
            return [(w / 2, 0), (w, h / 4), (w, 3 * h / 4), (w / 2, h), (0, 3 * h / 4), (0, h / 4)]
        return [(w / 4, 0), (3 * w / 4, 0), (w, h / 2), (3 * w / 4, h), (w / 4, h), (0, h / 2)]
    if shape == "circle":
        return _ellipse(w / 2, h / 2, w / 2, h / 2)
    return [(0, 0), (w, 0), (w, h), (0, h)]


def _offset_convex(pts, d):
    """Grow a convex polygon outward by d with sharp (mitred) corners."""
    n = len(pts)
    cx = sum(p[0] for p in pts) / n
    cy = sum(p[1] for p in pts) / n
    lines = []
    for i in range(n):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        L = math.hypot(dx, dy)
        nx, ny = dy / L, -dx / L
        if nx * ((x1 + x2) / 2 - cx) + ny * ((y1 + y2) / 2 - cy) < 0:
            nx, ny = -nx, -ny
        lines.append(((x1 + nx * d, y1 + ny * d), (dx, dy)))
    out = []
    for i in range(n):
        (p1, d1), (p2, d2) = lines[i - 1], lines[i]
        den = d1[0] * d2[1] - d1[1] * d2[0]
        t = ((p2[0] - p1[0]) * d2[1] - (p2[1] - p1[1]) * d2[0]) / den
        out.append((p1[0] + t * d1[0], p1[1] + t * d1[1]))
    return out


def make_spec(shape: str, art_w: float, art_h: float, frame: float, orient: str = "portrait",
              label: str = "", key=None) -> dict:
    """Everything needed to preview and print one frame size in one orientation.

    art_w x art_h are entered for portrait; landscape swaps them. The browser receives
    the finished polygons, so it never has to repeat this maths.
    """
    shape = shape if shape in SHAPES else "rect"
    w, h = float(art_w), float(art_h)
    if orient == "landscape":
        w, h = h, w
    art = _art_poly(shape, w, h)
    outer = _ellipse(w / 2, h / 2, w / 2 + frame, h / 2 + frame) if shape == "circle" else _offset_convex(art, frame)
    xs, ys = [p[0] for p in outer], [p[1] for p in outer]
    ow, oh = max(xs) - min(xs), max(ys) - min(ys)
    r = lambda pts: [[round(x, 3), round(y, 3)] for x, y in pts]
    return {"key": key, "label": label, "shape": shape, "orient": "landscape" if orient == "landscape" else "portrait",
            "art": [w, h], "frame": float(frame), "art_poly": r(art), "outer_poly": r(outer),
            "origin": [round(min(xs), 3), round(min(ys), 3)], "outer": [round(ow, 1), round(oh, 1)],
            "panels": 1 if max(ow, oh) <= BED else 2, "split": "v" if ow >= oh else "h"}


def spec_problem(spec: dict) -> str | None:
    """Why this size can't be printed on the A1, or None if it's fine."""
    ow, oh = spec["outer"]
    if min(ow, oh) > BED:
        return f"Printed size {ow:.0f} x {oh:.0f} mm: the shorter side must be {BED:.0f} mm or less to fit the A1."
    if max(ow, oh) > MAX_LONG:
        return f"Printed size {ow:.0f} x {oh:.0f} mm: the longer side must be {MAX_LONG:.0f} mm or less (two panels)."
    return None


DEFAULTS = {"orient": "portrait", "detail": 4, "brightness": 0.12, "contrast": 1.5,
            "zoom": 1.0, "panx": 0.0, "pany": -0.2}
LIMITS = {"detail": (1, 5), "brightness": (-0.4, 0.4), "contrast": (0.8, 2.2),
          "zoom": (1.0, 2.5), "panx": (-1.0, 1.0), "pany": (-1.0, 1.0)}


def clean_settings(raw: dict | None) -> dict:
    """Validate client settings; unknown keys dropped, values clamped. The frame is checked by the view."""
    raw = raw or {}
    out = dict(DEFAULTS)
    if raw.get("orient") in ORIENTS:
        out["orient"] = raw["orient"]
    try:
        out["frame"] = int(raw.get("frame"))
    except (TypeError, ValueError):
        out["frame"] = None
    for key, (lo, hi) in LIMITS.items():
        try:
            val = float(raw.get(key, out[key]))
        except (TypeError, ValueError):
            continue
        if math.isfinite(val):
            out[key] = min(hi, max(lo, val))
    out["detail"] = int(round(out["detail"]))
    return out


# --------------------------------------------------------------------------
# Step A: photo -> prepared luminance + subject mask (runs once per upload)
# --------------------------------------------------------------------------
_SESSION = None


def _rembg_session():
    global _SESSION
    if _SESSION is None:
        from rembg import new_session
        _SESSION = new_session("u2net_human_seg")
    return _SESSION


def prepare(photo: Image.Image, max_side: int = 1600, cutout: Image.Image | None = None) -> Image.Image:
    """Return an 'LA' image: L = tone-mapped grey, A = subject mask.

    `cutout` lets tests skip rembg by passing a ready RGBA cut-out.
    """
    import cv2

    photo = ImageOps.exif_transpose(photo).convert("RGB")
    photo.thumbnail((max_side, max_side), Image.LANCZOS)
    if cutout is None:  # rembg (and its model) only when the person must be cut out here
        from rembg import remove

        cutout = remove(photo, session=_rembg_session())
    cutout = cutout.convert("RGBA").resize(photo.size)
    arr = np.array(cutout)
    alpha = arr[..., 3] > 127
    if alpha.sum() < 0.02 * alpha.size:   # no person found: use the whole photo
        alpha[:] = True
    gray = cv2.cvtColor(np.array(photo), cv2.COLOR_RGB2GRAY)
    sigma = max(1.0, photo.width / 650)
    blur = cv2.GaussianBlur(gray, (0, 0), sigma)
    gray = cv2.addWeighted(gray, 1.8, blur, -0.8, 0)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    lum = gray.astype(np.float32) / 255
    lo, hi = np.percentile(lum[alpha], [2, 98])
    lum = np.clip((lum - lo) / max(hi - lo, 1e-3), 0, 1)
    la = np.dstack([(lum * 255).astype(np.uint8), (alpha * 255).astype(np.uint8)])
    return Image.fromarray(la, "LA")


# --------------------------------------------------------------------------
# Step B: settings + prepared image -> cells (mirrored in honeycomb.js)
# --------------------------------------------------------------------------
@dataclass
class Cell:
    x: float
    y: float
    ro: float
    ri: float   # 0 = solid cell


class Sampler:
    def __init__(self, la: Image.Image, aw: float, ah: float, s: dict):
        a = np.array(la)
        self.L = a[..., 0].astype(np.float32) / 255
        self.A = a[..., 1] > 127
        ih, iw = self.L.shape
        self.k = max(aw / iw, ah / ih) * s["zoom"]          # mm per pixel
        dw, dh = iw * self.k, ih * self.k
        self.ox = (aw - dw) / 2 + s["panx"] * (dw - aw) / 2
        self.oy = (ah - dh) / 2 + s["pany"] * (dh - ah) / 2
        self.iw, self.ih = iw, ih

    def _px(self, x, y):
        px = int(math.floor((x - self.ox) / self.k))
        py = int(math.floor((y - self.oy) / self.k))
        if 0 <= px < self.iw and 0 <= py < self.ih:
            return px, py
        return None

    def subject(self, x, y) -> bool:
        p = self._px(x, y)
        return bool(self.A[p[1], p[0]]) if p else False

    def lum(self, x, y, r) -> float:
        tot = 0.0
        for dx in (-0.5, 0, 0.5):
            for dy in (-0.5, 0, 0.5):
                p = self._px(x + dx * r, y + dy * r)
                tot += float(self.L[p[1], p[0]]) if p else 1.0
        return tot / 9


def make_cells(la: Image.Image, s: dict, spec: dict) -> list[Cell]:
    aw, ah = spec["art"]
    samp = Sampler(la, aw, ah, s)
    d_sub = DETAIL_CELL[s["detail"]]
    cells: list[Cell] = []
    for d, sub in ((d_sub * 3, False), (d_sub, True)):
        r0 = d / R3
        vh = 1.5 * r0
        a = d / 2
        row = 0
        while row * vh <= ah + r0:
            y = row * vh
            x = a if row % 2 else 0.0
            while x <= aw + a:
                if samp.subject(x, y) == sub:
                    if sub:
                        l = samp.lum(x, y, r0)
                        l = min(1.0, max(0.0, (l - 0.5) * s["contrast"] + 0.5 + s["brightness"])) ** GAMMA
                        dark = (1 - l) ** DARK_EXP
                        lw = max(dark * a * 1.05, MIN_WALL)
                    else:
                        lw = BG_WALL
                    cells.append(Cell(x, y, r0, 0.0 if lw >= a * 0.92 else r0 - lw / C30))
                x += d
            row += 1
    return cells


def _inside(poly, x, y) -> bool:
    """Point in polygon (ray casting); the browser port does the same."""
    hit = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def _area(poly) -> float:
    """Shoelace area of a polygon."""
    return abs(sum(poly[i - 1][0] * poly[i][1] - poly[i][0] * poly[i - 1][1] for i in range(len(poly)))) / 2


def _perimeter(poly) -> float:
    return sum(math.hypot(poly[i][0] - poly[i - 1][0], poly[i][1] - poly[i - 1][1]) for i in range(len(poly)))


HEX_AREA = 3 * R3 / 2  # area of a hexagon of circumradius 1


def cell_stats(cells: list[Cell], spec: dict) -> dict:
    """What the instant estimate needs (docs/honeycomb.md "Instant estimate"), from the cells and the frame
    polygons only, so the browser computes exactly the same numbers from its own cells:
    lattice_mm2: solid area of the cells whose centre is inside the art (hexagon minus hole);
    frame_mm2: the frame ring (outer polygon minus art polygon);
    wall_mm: the edges the printer traces: every hole's edge plus the outer outline."""
    art = spec["art_poly"]
    lattice = wall = 0.0
    count = 0
    for c in cells:
        if not _inside(art, c.x, c.y):
            continue
        count += 1
        lattice += HEX_AREA * (c.ro * c.ro - c.ri * c.ri)
        wall += 6 * c.ri  # a hexagon's side equals its circumradius
    return {"cells": count, "lattice_mm2": round(lattice, 1),
            "frame_mm2": round(_area(spec["outer_poly"]) - _area(art), 1),
            "wall_mm": round(wall + _perimeter(spec["outer_poly"]), 1)}


def _hex(x, y, r):
    return [(x + r * math.cos(math.pi / 6 + math.pi / 3 * i), y + r * math.sin(math.pi / 6 + math.pi / 3 * i)) for i in range(6)]


def lattice_geometry(cells: list[Cell], spec: dict):
    """(whole piece, frame ring), in mm, art origin top-left, y down. Whole = one connected part."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    art = Polygon(spec["art_poly"])
    frame = Polygon(spec["outer_poly"]).difference(art)
    polys = []
    for c in cells:
        outer = _hex(c.x, c.y, c.ro + 0.01)
        polys.append(Polygon(outer, [_hex(c.x, c.y, c.ri)]) if c.ri > 0 else Polygon(outer))
    honey = unary_union(polys).intersection(art)
    whole = unary_union([honey, frame]).buffer(0)
    # drop slivers thinner than ~0.45 mm (unprintable, and they make broken meshes)
    whole = whole.buffer(-0.225, join_style=2).buffer(0.225, join_style=2)
    parts = list(getattr(whole, "geoms", [whole]))
    parts.sort(key=lambda p: -p.area)
    dropped = sum(1 for p in parts[1:] if p.area > 0.5)
    return parts[0], frame, dropped


# --------------------------------------------------------------------------
# Renders
# --------------------------------------------------------------------------
def render_preview(geom, spec: dict, scale: int = 6) -> Image.Image:
    """Black lattice on a white wall, as the client saw it."""
    ow, oh = spec["outer"]
    ox, oy = spec["origin"]
    pad = 14
    W, H = int((ow + 2 * pad) * scale), int((oh + 2 * pad) * scale)
    mask = Image.new("L", (W, H), 0)
    dm = ImageDraw.Draw(mask)
    T = lambda cs: [((x - ox + pad) * scale, (y - oy + pad) * scale) for x, y in cs]
    dm.polygon(T(geom.exterior.coords), fill=255)
    for h in geom.interiors:
        dm.polygon(T(h.coords), fill=0)
    img = Image.new("RGB", (W, H), (246, 245, 241))
    sh = Image.new("L", (W, H), 0)
    sh.paste(mask, (int(0.6 * scale), int(1.0 * scale)))
    sh = sh.filter(ImageFilter.GaussianBlur(scale * 0.7)).point(lambda v: int(v * 0.35))
    img.paste((90, 88, 84), mask=sh)
    img.paste((18, 18, 18), mask=mask)
    if spec["panels"] == 2:
        aw, ah = spec["art"]
        d = ImageDraw.Draw(img)
        if spec["split"] == "h":
            y = (ah / 2 - oy + pad) * scale
            d.line([(0, y), (W, y)], fill=(200, 60, 60), width=1)
        else:
            x = (aw / 2 - ox + pad) * scale
            d.line([(x, 0), (x, H)], fill=(200, 60, 60), width=1)
    return img


# --------------------------------------------------------------------------
# 3D: STL package
# --------------------------------------------------------------------------
def _cs(geom):
    """shapely (multi)polygon in image coords (y down) -> manifold CrossSection (y up)."""
    from manifold3d import CrossSection, FillRule
    contours = []
    for g in getattr(geom, "geoms", [geom]):
        if g.geom_type != "Polygon" or g.area < 0.5:
            continue
        contours.append([(x, -y) for x, y in g.exterior.coords[:-1]])
        contours += [[(x, -y) for x, y in h.coords[:-1]] for h in g.interiors]
    return CrossSection(contours, FillRule.EvenOdd)


def _keyhole_cutters(cx, cy):
    """Keyhole in the back of the top frame bar (y up, mm). Head hole below, slot above."""
    from manifold3d import CrossSection, Manifold
    head_r, slot_w, slot_len = 3.0, 3.2, 3.0
    circ = lambda x, y: CrossSection.circle(head_r, 40).translate((x, y))
    lip = circ(cx, cy) + CrossSection.square((slot_w, slot_len)).translate((cx - slot_w / 2, cy))
    cavity = circ(cx, cy) + circ(cx, cy + slot_len) + CrossSection.square((2 * head_r, slot_len)).translate((cx - head_r, cy))
    lip_m = Manifold.extrude(lip, 1.6).translate((0, 0, FRAME_T - 1.5))
    cav_m = Manifold.extrude(cavity, FRAME_T - 1.5 - 2.0 + 0.01).translate((0, 0, 2.0))
    return lip_m + cav_m


def _body(geom_part, frame_part, keyholes):
    from manifold3d import Manifold
    body = Manifold.extrude(_cs(geom_part), LATTICE_T) + Manifold.extrude(_cs(frame_part), FRAME_T - LATTICE_T + 0.01).translate((0, 0, LATTICE_T - 0.01))
    if keyholes is not None:
        body = body - keyholes
    return body


def _to_trimesh(man):
    import trimesh
    m = man.to_mesh()
    return trimesh.Trimesh(vertices=np.asarray(m.vert_properties)[:, :3], faces=np.asarray(m.tri_verts), process=False)


KEY_R, KEY_SLOT = 3.0, 3.0   # keyhole head radius and slot length (mm)


def _keyhole_shape_img(cx, cy):
    """Keyhole cavity footprint in image coords (y down): head hole, slot running up."""
    from shapely.geometry import Point, box
    from shapely.ops import unary_union
    return unary_union([Point(cx, cy).buffer(KEY_R, 24), Point(cx, cy - KEY_SLOT).buffer(KEY_R, 24),
                        box(cx - KEY_R, cy - KEY_SLOT, cx + KEY_R, cy)])


def find_keyholes(spec: dict, frame) -> list[tuple[float, float]]:
    """Two keyholes as far apart as possible in the top part of the frame (image coords).
    Works for any shape: each must sit fully inside the frame with 1 mm to spare."""
    from shapely.geometry import LineString
    aw, ah = spec["art"]
    safe = frame.buffer(-1.0)
    cx0 = aw / 2

    def spot(x):
        line = LineString([(x, -1000), (x, 1000)])
        hit = frame.intersection(line)
        segs = [g for g in getattr(hit, "geoms", [hit]) if g.length > 0]
        if not segs:
            return None
        top = min(segs, key=lambda g: g.bounds[1])          # the band nearest the top
        y = (top.bounds[1] + top.bounds[3]) / 2 + KEY_SLOT / 2
        if top.bounds[1] > ah / 2:                           # only the upper half of the piece
            return None
        return (x, y) if safe.contains(_keyhole_shape_img(x, y)) else None

    dx = aw * 0.42
    while dx >= 8:
        a, b = spot(cx0 - dx), spot(cx0 + dx)
        if a and b:
            return [a, b]
        dx -= 1.0
    c = spot(cx0)
    return [c] if c else []


def _cutters(points):
    out = None
    for x, y in points:
        k = _keyhole_cutters(x, -y)          # image y down -> model y up
        out = k if out is None else out + k
    return out


def build_parts(la: Image.Image, settings: dict, spec: dict, order_label: str = "honeycomb") -> tuple[dict, Image.Image, dict]:
    """Return ({file name: STL bytes}, preview image, stats) for one order: each part is sliced on its own plate."""
    import trimesh
    from shapely.geometry import box

    s = clean_settings(settings)
    cells = make_cells(la, s, spec)
    geom, frame, dropped = lattice_geometry(cells, spec)
    aw, ah = spec["art"]
    preview = render_preview(geom, spec)
    keys = find_keyholes(spec, frame)
    ox, oy = spec["origin"]
    ow, oh = spec["outer"]
    big = box(ox - 1, oy - 1, ox + ow + 1, oy + oh + 1)

    files = {}
    if spec["panels"] == 1:
        files[f"{order_label}.stl"] = _to_trimesh(_body(geom, frame, _cutters(keys)))
    elif spec["split"] == "h":
        cut = ah / 2
        top_box = box(ox - 1, oy - 1, ox + ow + 1, cut)
        bot_box = box(ox - 1, cut, ox + ow + 1, oy + oh + 1)
        files[f"{order_label}_panel_top.stl"] = _to_trimesh(_body(geom.intersection(top_box), frame.intersection(top_box), _cutters(keys)))
        bottom = _to_trimesh(_body(geom.intersection(bot_box), frame.intersection(bot_box), None))
        bottom.apply_translation((0, cut, 0))
        files[f"{order_label}_panel_bottom.stl"] = bottom
    else:
        cut = aw / 2
        l_box = box(ox - 1, oy - 1, cut, oy + oh + 1)
        r_box = box(cut, oy - 1, ox + ow + 1, oy + oh + 1)
        lk = [k for k in keys if k[0] < cut]
        rk = [k for k in keys if k[0] >= cut]
        files[f"{order_label}_panel_left.stl"] = _to_trimesh(_body(geom.intersection(l_box), frame.intersection(l_box), _cutters(lk)))
        right = _to_trimesh(_body(geom.intersection(r_box), frame.intersection(r_box), _cutters(rk)))
        right.apply_translation((-cut, 0, 0))
        files[f"{order_label}_panel_right.stl"] = right
    if spec["panels"] == 2:
        files[f"{order_label}_joiner_x2.stl"] = trimesh.creation.box(extents=(9, 60, 2.0))
    del big

    stats = {"cells": len(cells), "loose_bits_removed": dropped, "outer_mm": list(spec["outer"]),
             "shape": spec["shape"], "orient": spec["orient"], "keyholes": len(keys),
             "keyhole_spacing_mm": round(abs(keys[1][0] - keys[0][0]), 1) if len(keys) == 2 else None,
             "parts": {}, "settings": s}
    parts = {}
    for name, mesh in files.items():
        parts[name] = mesh.export(file_type="stl")
        stats["parts"][name] = {"watertight": bool(mesh.is_watertight),
                                "volume_cm3": round(abs(mesh.volume) / 1000, 1),
                                "grams_pla": round(abs(mesh.volume) / 1000 * 1.24),
                                "bbox_mm": [round(float(v), 1) for v in mesh.extents]}
    return parts, preview, stats


def package(parts: dict, preview: Image.Image, stats: dict, spec: dict) -> bytes:
    """The staff download: every STL, the print preview and a README with the print settings."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, stl in parts.items():
            z.writestr(name, stl)
        pbuf = io.BytesIO()
        preview.save(pbuf, "PNG")
        z.writestr("preview.png", pbuf.getvalue())
        z.writestr("README.txt", _readme(spec, stats["settings"], stats))
    return buf.getvalue()


def build_package(la: Image.Image, settings: dict, spec: dict, order_label: str = "honeycomb") -> tuple[bytes, Image.Image, dict]:
    """Return (zip bytes, preview image, stats) for one order."""
    parts, preview, stats = build_parts(la, settings, spec, order_label)
    return package(parts, preview, stats, spec), preview, stats


SHAPE_NAMES = {"rect": "rectangle", "hexagon": "hexagon", "circle": "circle/oval"}


def _readme(spec, s, stats):
    lines = [
        "Mr. ST Makes - honeycomb wall art", "",
        f"Frame: {spec.get('label') or ''} {SHAPE_NAMES[spec['shape']]}, {spec['orient']}, "
        f"{spec['outer'][0]:.0f} x {spec['outer'][1]:.0f} mm. Detail {s['detail']} ({DETAIL_CELL[s['detail']]} mm face cells).", "",
        "Print (Bambu Studio, Bambu Lab A1):",
        "- One colour: black PLA (matte looks best). Front face is already on the bed (z = 0).",
        "- 0.4 mm nozzle, 0.2 mm layers, Arachne walls with Detect thin walls on, 2 walls, 15% infill, no supports.",
        "- Elephant foot compensation 0.15 mm, first layer line width 0.42 mm, Avoid crossing walls on.",
        "- Clean the plate; add a brim only if corners lift.",
    ]
    if stats["keyholes"] == 2:
        lines.append(f"- Hang on two screws {stats['keyhole_spacing_mm']} mm apart (keyholes in the back of the top of the frame).")
    elif stats["keyholes"] == 1:
        lines.append("- Hang on one screw (keyhole in the back of the top of the frame).")
    else:
        lines.append("- No room for keyholes in this frame: hang with Command strips.")
    if spec["panels"] == 2:
        a, b = ("top", "bottom") if spec["split"] == "h" else ("left", "right")
        lines += ["", f"Two panels: print the {a} and {b} panels, plus the joiner plate twice.",
                  "Glue the panels edge to edge (CA glue), then glue a joiner plate across the seam",
                  "on the back of the frame where the seam crosses it."]
    lines += ["", "Parts:"] + [f"- {n}: {p['grams_pla']} g, {p['bbox_mm']} mm, watertight={p['watertight']}"
                               for n, p in stats["parts"].items()]
    return "\n".join(lines) + "\n"
