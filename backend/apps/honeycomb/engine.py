"""Honeycomb wall-art engine.

Copied from the old honeycomb app (studio/engine.py; #242). No Django imports: only numpy and PIL at module
level, so the API can call make_spec / spec_problem / clean_settings; opencv, rembg, shapely, manifold3d and
trimesh are imported inside the steps that need them, which run on the honeycomb worker.

One pipeline shared by the live browser preview (the store's TypeScript port of honeycomb.js)
and the server-side final render / STL build. Keep the two in sync: any change
to the cell rules here must be mirrored in the browser.

Two styles (docs/honeycomb.md):
- honeycomb: a single black lattice (frame + honeycomb) that hangs directly on a
  white wall. Every cell keeps a wall, so the whole piece is one connected part.
- line: a black ink-style line drawing and frame over an even white honeycomb mesh,
  printed in two colours (AMS). The mesh holds every stroke in place (#308, from the
  honeycomb app's commit 4136eff).
"""
from __future__ import annotations

import io
import math
import zipfile
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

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

# Line-art style (two colours: black drawing + frame, white mesh)
STYLES = ("honeycomb", "line", "duo")
LINE_T = 1.6         # black strokes, front layers; the white mesh fills around them and runs behind
LINE_STEP = 0.25     # mm per grid square when turning the ink map into strokes
LINE_GROW = 0.4      # every stroke grows by this radius, so strokes are at least 0.8 mm wide
LINE_MIN_AREA = 1.0  # mm2: specks smaller than this are dropped before growing
SMOOTH_KERNEL = (1, 4, 6, 4, 1)  # binomial blur of the stroke grid before its outline is traced (/16)
SMOOTH_PAD = 3       # grid squares of empty border round the field, so every outline closes
SMOOTH_UP = 4        # the outline is traced at LINE_STEP / 4
SMOOTH_RUN = 2       # traced points averaged with this many on each side (about 0.3 mm in all)
BRIDGE_W = 1.0       # white bridge tying a stroke that floats inside a mesh hole to the nearest wall
BRIDGE_MAX = 12.0    # mm: farther than this it is dropped instead (never happens with an 11 mm mesh)

# Black & white honeycomb ("duo"): the honeycomb is white; it turns black only where the person is
# dark or on a strong edge (outline, eyes, glasses, mouth). Colour sits on a front cap.
DUO_WALL = 0.5        # per cell side in the subject (1.0 mm shared wall: white shows, holes stay open)
DUO_BG_WALL = 0.5     # background grid walls (1.0 mm shared)
DUO_SOLID_T = 0.08    # tone below this: solid cell (deepest shadows)
DUO_INK = 150         # ink level (0..255) that counts as an edge
CAP_T = 0.8           # front colour layer (4 layers at 0.2 mm); the rest of the lattice is black
COLOUR_PPM = 6        # colour map resolution for printing (pixels per mm)

# Desk stand (#326, a product of its own since #336, offered with any piece): a low tapered plinth
# with a slot that follows the frame's own bottom edge, tilted back a little. Its STL is made from
# the frame by make_stand on the honeycomb worker.
STAND_H = 16.0        # plinth height
STAND_SINK = 8.0      # how far the frame sits into the slot (frame bar is 12 mm, so art stays clear)
STAND_TILT = 12.0     # degrees the frame leans back
STAND_CLEAR = 0.25    # slot clearance around the frame (each side)
STAND_TAPER = 2.0     # top of the plinth is this much smaller on every side


def stand_size(spec: dict) -> tuple[float, float]:
    """Plinth length (left-right) and depth (front-back) for a frame. The store draws it too (#328)."""
    ow, oh = spec["outer"]
    return min(max(ow * 0.72, 100.0), 240.0), min(max(oh * 0.28, 60.0), 90.0)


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


DEFAULTS = {"style": "honeycomb", "orient": "portrait", "detail": 4, "brightness": 0.12, "contrast": 1.5,
            "zoom": 1.0, "panx": 0.0, "pany": -0.2, "lines": 0.7, "weight": 0.05, "mesh": 4.5, "dark": 0.36}
LIMITS = {"detail": (1, 5), "brightness": (-0.4, 0.4), "contrast": (0.8, 2.2),
          "zoom": (1.0, 2.5), "panx": (-1.0, 1.0), "pany": (-1.0, 1.0),
          "lines": (0.0, 1.0), "weight": (0.0, 0.6), "mesh": (3.5, 11.0), "dark": (0.15, 0.6)}


def clean_settings(raw: dict | None) -> dict:
    """Validate client settings; unknown keys dropped, values clamped. The frame is checked by the view."""
    raw = raw or {}
    out = dict(DEFAULTS)
    if raw.get("style") in STYLES:
        out["style"] = raw["style"]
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


# The ink map is drawn like a pen drawing (#line art): coherent lines along the picture's flow, and the hair as strands.
# Scales are fractions of the prepared image's width, so they stay the same on the art at any upload size.
PEN_FLOW = 1 / 300        # smoothing of the flow (edge directions) the lines follow
PEN_LINE = 1 / 1100       # line width scale (the across-the-edge blur)
PEN_RUN = 1 / 350         # how far each line is smoothed along its own direction
PEN_LIFT = 0.45           # lifts the weaker lines, so faint features (nose, lips) still draw
HAIR_FLOW = 1 / 120       # the hair's flow, smoother, so strands sweep in long curves
HAIR_SEP = 1 / 55         # strands at least about this far apart (about 2.8 mm on a Medium frame)
HAIR_LEN = 1 / 12         # a strand runs at most this far each way from its seed
HAIR_STRAND = 1 / 450     # a strand's width in the map (the print grows it to the stroke width anyway)
HAIR_DARK = 0.3           # dark hair counts this much: the strands draw it, not a black mass
HAIR_SEED = 7             # strands are placed by a fixed random seed: the same photo always draws the same
# A skin blob counts as the face only when it is shaped like one; otherwise no strands are drawn at all.
HEAD_FILL = 0.5           # it fills at least this much of its box (an oval fills about 0.79)
HEAD_ASPECT = (0.8, 2.2)  # its height over its width (light hair makes the blob the whole head, so taller)
HEAD_LOW = 0.7            # it ends above this fraction of the person's height (a shirt reaches further down)
HEAD_WIDE = (0.15, 0.8)   # its width as a fraction of the person's (a hand is narrower, shoulders wider)
HEAD_MID = 0.25           # its centre is at most this fraction of the person's width from the middle (hands are not)
INK_MIN_W = 1100          # small photos are drawn at least this wide, then scaled back: the line scales stay >= 1 px


def _flow(g: np.ndarray, sigma: float):
    """Edge tangent flow from the smoothed structure tensor: unit (tx, ty) along the edges and strands."""
    import cv2
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    jxx, jxy, jyy = (cv2.GaussianBlur(a, (0, 0), sigma) for a in (gx * gx, gx * gy, gy * gy))
    th = 0.5 * np.arctan2(2 * jxy, jxx - jyy)          # the gradient's direction; the tangent is square to it
    return (-np.sin(th)).astype(np.float32), np.cos(th).astype(np.float32)


def _fdog(g: np.ndarray, tx: np.ndarray, ty: np.ndarray, sc: float, sm: float, rho: float = 0.99) -> np.ndarray:
    """Flow-based difference of Gaussians (Kang, Lee and Chui, "Coherent line drawing", 2007): a DoG across each
    edge, then averaged along the edge's own curve, so lines come out long, smooth and unbroken. Negative = ink."""
    import cv2
    h, w = g.shape
    X, Y = np.meshgrid(np.arange(w, dtype=np.float32), np.arange(h, dtype=np.float32))
    read = lambda img, x, y: cv2.remap(img, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    ss = 1.6 * sc
    across = np.zeros_like(g)
    for t in range(-int(math.ceil(3 * ss)), int(math.ceil(3 * ss)) + 1):
        k = math.exp(-t * t / (2 * sc * sc)) / sc - rho * math.exp(-t * t / (2 * ss * ss)) / ss
        across += k * read(g, X + t * ty, Y - t * tx)
    out, total = across.copy(), np.ones_like(g)
    for sign in (1, -1):
        px, py, dx, dy = X.copy(), Y.copy(), tx * sign, ty * sign
        for s in range(1, int(3 * sm) + 1):
            px += dx
            py += dy
            k = math.exp(-s * s / (2 * sm * sm))
            out += k * read(across, px, py)
            total += k
            nx, ny = read(tx, px, py), read(ty, px, py)
            flip = np.where(nx * dx + ny * dy < 0, -1, 1).astype(np.float32)   # keep going the same way
            dx, dy = nx * flip, ny * flip
    return out / total


def _head(rgb: np.ndarray, alpha: np.ndarray, g: np.ndarray):
    """(face oval, hair) bool images for a colour portrait, or None. The face is found by skin colour: the
    topmost fair-sized skin blob on the person (light hair is skin-coloured too, so the blob can be the whole
    head). The face is an oval in its lower middle; the rest of the head above the chin is hair."""
    import cv2
    ycc = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb)
    skin = (ycc[..., 1] > 135) & (ycc[..., 1] < 180) & (ycc[..., 2] > 85) & (ycc[..., 2] < 135) & alpha
    k = max(3, int(round(rgb.shape[1] / 150)) | 1)
    skin = cv2.morphologyEx(skin.astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8))
    n, _, st, _ = cv2.connectedComponentsWithStats(skin)
    rows, cols = np.nonzero(alpha.any(axis=1))[0], np.nonzero(alpha.any(axis=0))[0]
    top, tall, wide = int(rows[0]), int(rows[-1] - rows[0] + 1), int(cols[-1] - cols[0] + 1)
    mid = (cols[0] + cols[-1]) / 2

    def face_like(i):  # a skin-coloured shirt or bare arms join the face into one big blob: that is no face
        x, y, fw, fh, area = st[i]
        return (area >= 0.005 * alpha.sum() and area >= HEAD_FILL * fw * fh and HEAD_ASPECT[0] <= fh / fw <= HEAD_ASPECT[1]
                and y + fh <= top + HEAD_LOW * tall and HEAD_WIDE[0] * wide <= fw <= HEAD_WIDE[1] * wide
                and abs(x + fw / 2 - mid) <= HEAD_MID * wide)

    blobs = [i for i in range(1, n) if face_like(i)]
    if not blobs:
        return None  # no face found for sure: no strands, the lines draw the hair
    x, y, fw, fh, _ = st[min(blobs, key=lambda i: st[i][1])]
    face = np.zeros(alpha.shape, np.uint8)
    cv2.ellipse(face, (int(x + fw / 2), int(y + fh * 0.6)), (int(fw * 0.36), int(fh * 0.42)), 0, 0, 360, 1, -1)
    head = np.zeros_like(alpha)
    head[top:int(y + fh * 0.8), max(0, int(x - 0.1 * fw)):int(x + 1.1 * fw)] = True
    hair = head & alpha & (face == 0)
    hair = cv2.morphologyEx(hair.astype(np.uint8), cv2.MORPH_OPEN, np.ones((9, 9), np.uint8)) > 0
    return face > 0, hair


def _strands(hair: np.ndarray, tx: np.ndarray, ty: np.ndarray, dark: np.ndarray, sep: float, length: float):
    """Evenly spaced streamlines along the hair's flow (after Jobard and Lefer): each strand starts at a random
    seed (more often where the hair is dark), runs both ways until it leaves the hair or comes near another
    strand, and turns gently, so it reads as a pen stroke. Returns point arrays (x, y in pixels)."""
    h, w = hair.shape
    cs = max(1, int(sep * 0.9))
    taken = np.zeros((h // cs + 1, w // cs + 1), bool)
    rng = np.random.default_rng(HAIR_SEED)
    ys, xs = np.nonzero(hair)
    lines = []
    for i in rng.permutation(len(xs))[: max(1, len(xs) // int(sep * sep / 4 + 1))]:
        x0, y0 = float(xs[i]), float(ys[i])
        if taken[int(y0) // cs, int(x0) // cs] or rng.random() > 0.35 + 0.65 * dark[int(y0), int(x0)]:
            continue
        pts = [(x0, y0)]
        for sign in (1, -1):
            x, y = x0, y0
            dx, dy = tx[int(y), int(x)] * sign, ty[int(y), int(x)] * sign
            run = []
            for _ in range(int(length)):
                x, y = x + dx, y + dy
                if not (0 <= x < w - 1 and 0 <= y < h - 1) or not hair[int(y), int(x)]:
                    break
                if taken[int(y) // cs, int(x) // cs] and len(run) > 2:
                    break
                nx, ny = tx[int(y), int(x)], ty[int(y), int(x)]
                if nx * dx + ny * dy < 0:
                    nx, ny = -nx, -ny
                dx, dy = 0.7 * dx + 0.3 * nx, 0.7 * dy + 0.3 * ny
                norm = math.hypot(dx, dy) or 1.0
                dx, dy = dx / norm, dy / norm
                run.append((x, y))
            pts = run[::-1] + pts if sign == -1 else pts + run
        if len(pts) < 0.3 * length:
            continue
        for x, y in pts:
            taken[int(y) // cs, int(x) // cs] = True
        lines.append(np.array(pts))
    return lines


def ink_map(gray: np.ndarray, alpha: np.ndarray, rgb: np.ndarray | None = None) -> np.ndarray:
    """Line-art strength (uint8, 255 = surely ink) from a grey image (0..1 floats) and subject mask, drawn like a
    pen drawing on white paper.

    Lines: a flow-based difference of Gaussians (_fdog), so every line is long and smooth along the picture's own
    flow, scaled to the strongest lines on the person and lifted (PEN_LIFT) so faint features still draw. Very
    dark areas (pupils, deep shadow) count as ink. With the colour photo (`rgb`) and a face found, the hair is drawn
    as flowing strands (_strands) instead of its patchy edges. The silhouette gets an outline. Nothing outside the
    subject is inked. A photo narrower than INK_MIN_W is drawn larger and scaled back, so its lines stay fine.
    """
    import cv2
    gray = gray.astype(np.float32)
    h, w = gray.shape
    if w < INK_MIN_W:
        up = INK_MIN_W / w
        big = (INK_MIN_W, int(round(h * up)))
        ink = ink_map(cv2.resize(gray, big, interpolation=cv2.INTER_CUBIC),
                      cv2.resize(alpha.astype(np.uint8), big, interpolation=cv2.INTER_NEAREST) > 0,
                      None if rgb is None else cv2.resize(rgb, big, interpolation=cv2.INTER_CUBIC))
        ink = cv2.resize(ink, (w, h), interpolation=cv2.INTER_AREA)
        ink[~alpha] = 0
        return ink
    g = cv2.bilateralFilter(gray, 0, 0.08, max(2.0, w / 400))       # flatten skin, keep edges
    lo, hi = np.percentile(g[alpha], [2, 98])
    g = np.clip((g - lo) / max(hi - lo, 1e-3), 0, 1).astype(np.float32)
    tx, ty = _flow(g, w * PEN_FLOW)
    line = -_fdog(g, tx, ty, w * PEN_LINE, w * PEN_RUN)
    line = np.clip(line / max(float(np.percentile(line[alpha], 99)), 1e-4), 0, 1) ** PEN_LIFT
    dark = np.clip((0.22 - cv2.GaussianBlur(g, (0, 0), max(1.0, w / 900))) / 0.22, 0, 1)
    ink = np.maximum(line, dark * 0.9)
    found = _head(rgb, alpha, g) if rgb is not None else None
    if found is not None and found[1].any():
        _, hair = found
        htx, hty = _flow(g, w * HAIR_FLOW)
        darkness = 1 - cv2.GaussianBlur(g, (0, 0), w / 200)
        strands = np.zeros(alpha.shape, np.uint8)
        width = max(2, int(round(w * HAIR_STRAND)))
        for pts in _strands(hair, htx, hty, darkness, w * HAIR_SEP, w * HAIR_LEN):
            cv2.polylines(strands, [np.round(pts * 16).astype(np.int32)[:, None, :]], False, 255, width,
                          cv2.LINE_AA, shift=4)
        ink[hair] = dark[hair] * 0.9 * HAIR_DARK
        ink = np.maximum(ink, strands.astype(np.float32) / 255)
    k = max(1, int(round(w / 400)))
    ring = cv2.morphologyEx(alpha.astype(np.uint8), cv2.MORPH_GRADIENT, np.ones((2 * k + 1, 2 * k + 1), np.uint8)) > 0
    ink[ring & alpha] = 1.0
    ink[~alpha] = 0
    return np.round(np.clip(ink, 0, 1) * 255).astype(np.uint8)


def upgrade_prepared(img: Image.Image) -> Image.Image:
    """Older uploads were 'LA' (no ink channel): add one from the grey, as RGBA."""
    if img.mode == "RGBA":
        return img
    a = np.array(img.convert("LA"))
    alpha = a[..., 1] > 127
    if not alpha.any():
        alpha[:] = True
    ink = ink_map(a[..., 0].astype(np.float32) / 255, alpha)
    return Image.fromarray(np.dstack([a[..., 0], ink, np.zeros_like(ink), a[..., 1]]), "RGBA")


def prepare(photo: Image.Image, max_side: int = 1600, cutout: Image.Image | None = None) -> Image.Image:
    """Return an 'RGBA' image: R = tone-mapped grey, G = line-art ink, B unused, A = subject mask.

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
    ink = ink_map(gray.astype(np.float32) / 255, alpha, np.array(photo))
    sigma = max(1.0, photo.width / 650)
    blur = cv2.GaussianBlur(gray, (0, 0), sigma)
    gray = cv2.addWeighted(gray, 1.8, blur, -0.8, 0)
    gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    lum = gray.astype(np.float32) / 255
    lo, hi = np.percentile(lum[alpha], [2, 98])
    lum = np.clip((lum - lo) / max(hi - lo, 1e-3), 0, 1)
    out = np.dstack([(lum * 255).astype(np.uint8), ink, np.zeros_like(ink), (alpha * 255).astype(np.uint8)])
    return Image.fromarray(out, "RGBA")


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
        self.A = a[..., -1] > 127
        self.I = a[..., 1] if la.mode == "RGBA" else None   # ink (line style)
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
                if samp.subject(x, y) == sub and s.get("style") == "duo":
                    if sub:
                        t = min(1.0, max(0.0, (samp.lum(x, y, r0) - 0.5) * s["contrast"] + 0.5 + s["brightness"]))
                        lw = a if t < DUO_SOLID_T else DUO_WALL
                    else:
                        lw = DUO_BG_WALL
                    cells.append(Cell(x, y, r0, 0.0 if lw >= a * 0.92 else r0 - lw / C30))
                elif samp.subject(x, y) == sub:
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


def mesh_cells(spec: dict, d: float) -> list[Cell]:
    """Even honeycomb over the whole art box: cell size d across flats, BG_WALL walls."""
    aw, ah = spec["art"]
    r0, a = d / R3, d / 2
    vh = 1.5 * r0
    cells: list[Cell] = []
    row = 0
    while row * vh <= ah + r0:
        y = row * vh
        x = a if row % 2 else 0.0
        while x <= aw + a:
            cells.append(Cell(x, y, r0, r0 - BG_WALL / C30))
            x += d
        row += 1
    return cells

def line_threshold(s: dict) -> int:
    """'More lines' lowers the ink level a grid square needs to become a stroke (0..255)."""
    return int(math.floor(255 * (0.8 - 0.65 * s["lines"]) + 0.5))

def _disk(R: float) -> np.ndarray:
    rr = int(math.ceil(R))
    return np.array([[1 if dx * dx + dy * dy <= R * R + 1e-9 else 0 for dx in range(-rr, rr + 1)]
                     for dy in range(-rr, rr + 1)], np.uint8)

def line_mask(img: Image.Image, s: dict, spec: dict) -> np.ndarray:
    """Strokes on a LINE_STEP grid over the art box (uint8 0/1, row = y). Mirrored in honeycomb.js.

    1. sample the ink at each square's centre, 2. keep squares at or above the threshold,
    3. drop specks under LINE_MIN_AREA (8-connected), 4. grow by LINE_GROW + weight (disk).
    """
    import cv2
    aw, ah = spec["art"]
    g = LINE_STEP
    nx, ny = int(math.ceil(aw / g)), int(math.ceil(ah / g))
    samp = Sampler(img, aw, ah, s)
    ink = samp.I if samp.I is not None else upgrade_prepared(img).getchannel("G")
    ink = np.asarray(ink)
    px = np.floor(((np.arange(nx) + 0.5) * g - samp.ox) / samp.k).astype(np.int64)
    py = np.floor(((np.arange(ny) + 0.5) * g - samp.oy) / samp.k).astype(np.int64)
    vx = (px >= 0) & (px < samp.iw)
    vy = (py >= 0) & (py < samp.ih)
    v = ink[np.clip(py, 0, samp.ih - 1)][:, np.clip(px, 0, samp.iw - 1)]
    v = np.where(vy[:, None] & vx[None, :], v, 0)
    on = (v >= line_threshold(s)).astype(np.uint8)
    n, lab, st, _ = cv2.connectedComponentsWithStats(on, connectivity=8)
    small = st[:, cv2.CC_STAT_AREA] < LINE_MIN_AREA / (g * g)
    small[0] = False
    on[small[lab]] = 0
    return cv2.dilate(on, _disk((LINE_GROW + s["weight"]) / g))

def mask_geometry(mask: np.ndarray, g: float = LINE_STEP):
    """Grid mask -> shapely (multi)polygon in mm (each square is g x g, top-left at the origin)."""
    import cv2
    from shapely.geometry import LineString, Point, Polygon
    from shapely.ops import unary_union

    contours, hier = cv2.findContours(mask.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    if hier is None:
        return Polygon()
    hier = hier[0]
    mm = lambda c: [((p[0][0] + 0.5) * g, (p[0][1] + 0.5) * g) for p in c]
    polys = []
    for i, c in enumerate(contours):
        if hier[i][3] != -1:
            continue
        shell = mm(c)
        if len(shell) < 3:
            polys.append((Point(shell[0]) if len(shell) == 1 else LineString(shell)).buffer(1e-3))
            continue
        holes, j = [], hier[i][2]
        while j != -1:
            h = mm(contours[j])
            if len(h) >= 3:
                holes.append(h)
            j = hier[j][0]
        polys.append(Polygon(shell, holes).buffer(0))
    # contours run through square centres: grow by half a square to the real edges
    return unary_union(polys).buffer(g / 2, join_style=2)


def stroke_field(mask: np.ndarray) -> np.ndarray:
    """The stroke grid blurred by SMOOTH_KERNEL, with SMOOTH_PAD empty squares round it (float32, 0..1). Its 0.5
    level, read between square centres, is the strokes' smooth outline: the print traces it here, the browser
    paints it (web-shared/honeycomb/cells.ts strokeField), so curves come out as curves, not grid steps."""
    import cv2
    k = np.array(SMOOTH_KERNEL, np.float32) / sum(SMOOTH_KERNEL)
    f = np.pad(mask.astype(np.float32), SMOOTH_PAD)
    return cv2.sepFilter2D(f, -1, k, k, borderType=cv2.BORDER_CONSTANT)


def smooth_raster(mask: np.ndarray) -> np.ndarray:
    """stroke_field read at every LINE_STEP / SMOOTH_UP pixel and cut at 0.5 (bool). With an exact scale,
    OpenCV's bilinear pixel p reads the field at (p + 0.5) / SMOOTH_UP - 0.5, clamped at the edges; the browser
    reads it the same way (cells.ts smoothCount)."""
    import cv2
    f = stroke_field(mask)
    h, w = f.shape
    return cv2.resize(f, (w * SMOOTH_UP, h * SMOOTH_UP), interpolation=cv2.INTER_LINEAR) >= 0.5


def smooth_mask_geometry(mask: np.ndarray, g: float = LINE_STEP):
    """Grid mask -> shapely (multi)polygon in mm along the smooth outline of stroke_field (marching squares:
    the field is interpolated between square centres at g / SMOOTH_UP and cut at 0.5)."""
    import cv2
    from shapely.geometry import Polygon
    from shapely.ops import unary_union

    up = SMOOTH_UP
    big = smooth_raster(mask)
    contours, hier = cv2.findContours(big.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)
    if hier is None:
        return Polygon()
    hier = hier[0]
    step = g / up

    def mm(c):
        # the traced pixels still step by a pixel: average each with its neighbours along the outline (a closed
        # ring), drop the points a straight line covers, then pixels to mm: field square i is grid square
        # i - SMOOTH_PAD, centred at (i - SMOOTH_PAD + 0.5) g
        c = c[:, 0, :].astype(np.float64)
        if len(c) >= 2 * SMOOTH_RUN + 1:
            c = sum(np.roll(c, s, axis=0) for s in range(-SMOOTH_RUN, SMOOTH_RUN + 1)) / (2 * SMOOTH_RUN + 1)
        c = cv2.approxPolyDP(c.astype(np.float32)[:, None, :], 0.25, True)[:, 0, :].astype(np.float64)
        return (c + 0.5) * step - SMOOTH_PAD * g

    polys = []
    for i, c in enumerate(contours):
        if hier[i][3] != -1 or len(c) < 3:
            continue
        shell = mm(c)
        if len(shell) < 3:
            continue
        holes, j = [], hier[i][2]
        while j != -1:
            if len(contours[j]) >= 3 and len(h := mm(contours[j])) >= 3:
                holes.append(h)
            j = hier[j][0]
        polys.append(Polygon(shell, holes).buffer(0))
    return unary_union(polys)


def line_stats(mask: np.ndarray, cells: list[Cell], spec: dict) -> dict:
    """What the line-art estimate needs (docs/honeycomb.md "Line art"), so the browser gets exactly the same numbers
    from its own mask and mesh: black_mm2, the stroke squares (LINE_STEP grid) whose centre is inside the art (front
    LINE_T, black); mesh_mm2, the mesh walls of the cells whose centre is inside the art (the rule of cell_stats;
    the white front layer is this minus the strokes over it); art_mm2, the art (the white backing behind it all);
    frame_mm2, the frame ring."""
    art = spec["art_poly"]
    g = LINE_STEP
    iy, ix = np.nonzero(mask)
    x, y = (ix + 0.5) * g, (iy + 0.5) * g
    inside = np.zeros(x.shape, bool)
    n = len(art)
    for i in range(n):  # the ray casting of _inside, for every stroke square at once
        x1, y1 = art[i]
        x2, y2 = art[i - 1]
        if y1 == y2:
            continue
        cross = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1)
        inside ^= cross
    mesh = sum(HEX_AREA * (c.ro * c.ro - c.ri * c.ri) for c in cells if _inside(art, c.x, c.y))
    return {"black_mm2": round(int(inside.sum()) * g * g, 1), "mesh_mm2": round(mesh, 1),
            "art_mm2": round(_area(art), 1), "frame_mm2": round(_area(spec["outer_poly"]) - _area(art), 1)}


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


def _opening(geom, r=0.225):
    return geom.buffer(-r, join_style=2).buffer(r, join_style=2)


def line_geometry(mask: np.ndarray, cells: list[Cell], spec: dict) -> dict:
    """Two-colour line art. Returns shapely parts (mm, art origin top-left, y down):
    lines (black, front LINE_T), frame (black ring), white_front (mesh around the strokes,
    front LINE_T), white_back (mesh + under every stroke, LINE_T to LATTICE_T), dropped."""
    from shapely.geometry import LineString, Polygon
    from shapely.ops import nearest_points, unary_union

    art = Polygon(spec["art_poly"])
    frame = Polygon(spec["outer_poly"]).difference(art)
    mesh = unary_union([Polygon(_hex(c.x, c.y, c.ro + 0.01), [_hex(c.x, c.y, c.ri)]) for c in cells]).intersection(art)
    lines = smooth_mask_geometry(mask).intersection(art)
    whole = _opening(unary_union([mesh, lines, frame]).buffer(0))
    parts = sorted(getattr(whole, "geoms", [whole]), key=lambda p: -p.area)
    # a stroke floating inside a big mesh hole (an open mesh): tie it to the nearest wall with a thin white bridge
    bridges = []
    for p in parts[1:]:
        if p.area > 0.5 and p.distance(parts[0]) < BRIDGE_MAX:
            a, b = nearest_points(p, parts[0])
            bridges.append(LineString([a, b]).buffer(BRIDGE_W / 2, cap_style=1).intersection(art))
    if bridges:
        mesh = unary_union([mesh, *bridges])
        whole = _opening(unary_union([mesh, lines, frame]).buffer(0))
        parts = sorted(getattr(whole, "geoms", [whole]), key=lambda p: -p.area)
    dropped = sum(1 for p in parts[1:] if p.area > 0.5)
    keep = parts[0]
    lines = _opening(lines.intersection(keep))
    back = keep.intersection(art)
    front = _opening(back.intersection(mesh).difference(lines))
    return {"lines": lines, "frame": frame, "white_front": front, "white_back": back, "dropped": dropped}


def colour_map(img: Image.Image, s: dict, spec: dict, ppm: int = COLOUR_PPM):
    """Black & white style: (black, subject) maps over the art box, ppm pixels per mm (row = y).
    Black = on the person and darker than s["dark"], or on an edge (ink >= DUO_INK).
    The store's preview paints the same rule per pixel (#328)."""
    aw, ah = spec["art"]
    samp = Sampler(img, aw, ah, s)
    ink = np.asarray(samp.I if samp.I is not None else upgrade_prepared(img).getchannel("G"))
    W, H = int(round(aw * ppm)), int(round(ah * ppm))
    X, Y = np.meshgrid((np.arange(W) + 0.5) / ppm, (np.arange(H) + 0.5) / ppm)
    px = np.floor((X - samp.ox) / samp.k).astype(np.int64)
    py = np.floor((Y - samp.oy) / samp.k).astype(np.int64)
    inside = (px >= 0) & (px < samp.iw) & (py >= 0) & (py < samp.ih)
    px, py = np.clip(px, 0, samp.iw - 1), np.clip(py, 0, samp.ih - 1)
    subj = inside & samp.A[py, px]
    t = np.clip((samp.L[py, px] - 0.5) * s["contrast"] + 0.5 + s["brightness"], 0, 1)
    black = subj & ((t < s["dark"]) | (ink[py, px] >= DUO_INK))
    return black, subj


def duo_geometry(cells: list[Cell], black: np.ndarray, spec: dict) -> dict:
    """Lattice (one connected part incl. frame) + the white front cap (lattice minus black areas)."""
    from shapely.geometry import Polygon
    geom, frame, dropped = lattice_geometry(cells, spec)
    art = Polygon(spec["art_poly"])
    black_geom = mask_geometry(black.astype(np.uint8), 1.0 / COLOUR_PPM) if black.any() else Polygon()
    cap = _opening(geom.intersection(art).difference(black_geom), 0.15)     # no white slivers under 0.3 mm
    return {"geom": geom, "frame": frame, "cap": cap, "dropped": dropped}


def render_duo_preview(geom, frame, spec: dict, black: np.ndarray, subj: np.ndarray, ppm: int = COLOUR_PPM,
                       scale: int = 6) -> Image.Image:
    """Black & white style on a white wall. Holes show the wall; small holes look darker
    because the wall behind them is in shade."""
    ow, oh = spec["outer"]
    ox, oy = spec["origin"]
    aw, ah = spec["art"]
    pad = 14
    W, H = int((ow + 2 * pad) * scale), int((oh + 2 * pad) * scale)
    T = lambda cs: [((x - ox + pad) * scale, (y - oy + pad) * scale) for x, y in cs]

    def mask_of(g):
        m = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(m)
        for p in sorted([p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon"], key=lambda p: -p.area):
            d.polygon(T(p.exterior.coords), fill=255)
            for h in p.interiors:
                d.polygon(T(h.coords), fill=0)
        return np.array(m) > 127
    piece, fr = mask_of(geom), mask_of(frame)
    Xs = (np.arange(W) + 0.5) / scale - pad + ox
    Ys = (np.arange(H) + 0.5) / scale - pad + oy
    ix = np.clip(np.floor(Xs * ppm).astype(int), 0, black.shape[1] - 1)
    iy = np.clip(np.floor(Ys * ppm).astype(int), 0, black.shape[0] - 1)
    inart = ((Ys >= 0) & (Ys < ah))[:, None] & ((Xs >= 0) & (Xs < aw))[None, :]
    B = black[iy][:, ix] & inart
    Sb = subj[iy][:, ix] & inart
    img = np.empty((H, W, 3), np.uint8)
    img[:] = (240, 239, 235)
    img[Sb & ~piece] = (120, 118, 114)
    img[~Sb & inart & ~piece] = (226, 224, 219)
    img[piece & ~B] = (250, 249, 246)
    img[piece & B] = (20, 20, 20)
    img[fr] = (20, 20, 20)
    out = Image.fromarray(img)
    if spec["panels"] == 2:
        d = ImageDraw.Draw(out)
        if spec["split"] == "h":
            y = (ah / 2 - oy + pad) * scale
            d.line([(0, y), (W, y)], fill=(200, 60, 60), width=1)
        else:
            x = (aw / 2 - ox + pad) * scale
            d.line([(x, 0), (x, H)], fill=(200, 60, 60), width=1)
    return out


# --------------------------------------------------------------------------
# Renders
# --------------------------------------------------------------------------
def render_preview(geom, spec: dict, scale: int = 6, white=None, stand: bool = False) -> Image.Image:
    """Black lattice (and, for line art, the white mesh under it) on a white wall, as the client saw it."""
    ow, oh = spec["outer"]
    ox, oy = spec["origin"]
    pad = 14
    extra = STAND_H - STAND_SINK if stand else 0
    W, H = int((ow + 2 * pad) * scale), int((oh + 2 * pad + extra) * scale)
    T = lambda cs: [((x - ox + pad) * scale, (y - oy + pad) * scale) for x, y in cs]

    from shapely.geometry import Polygon

    def raster(g):
        m = Image.new("L", (W, H), 0)
        dm = ImageDraw.Draw(m)
        # biggest first: a stroke can sit inside another polygon's hole (the silhouette outline)
        polys = [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and not p.is_empty]
        for p in sorted(polys, key=lambda p: -Polygon(p.exterior).area):
            dm.polygon(T(p.exterior.coords), fill=255)
            for h in p.interiors:
                dm.polygon(T(h.coords), fill=0)
        return m

    mask = raster(geom)
    wmask = raster(white) if white is not None else None
    img = Image.new("RGB", (W, H), (246, 245, 241))
    sh = Image.new("L", (W, H), 0)
    sh.paste(mask if wmask is None else ImageChops.lighter(mask, wmask), (int(0.6 * scale), int(1.0 * scale)))
    soft, depth = (0.45, 0.55) if wmask is not None else (0.7, 0.35)   # white mesh needs a crisper shadow to read
    sh = sh.filter(ImageFilter.GaussianBlur(scale * soft)).point(lambda v: int(v * depth))
    img.paste((90, 88, 84), mask=sh)
    if wmask is not None:
        img.paste((255, 255, 255), mask=wmask)
    img.paste((18, 18, 18), mask=mask)
    if stand:                                   # front view of the plinth, frame sunk into it
        L, _ = stand_size(spec)
        cx = (ow / 2 + pad) * scale
        top, bot = (oh + pad - STAND_SINK) * scale, (oh + pad + extra) * scale
        tw, bw = (L / 2 - STAND_TAPER) * scale, (L / 2) * scale
        dd = ImageDraw.Draw(img)
        dd.polygon([(cx - tw, top), (cx + tw, top), (cx + bw, bot), (cx - bw, bot)], fill=(38, 38, 38))
        dd.line([(cx - tw, top), (cx + tw, top)], fill=(70, 70, 70), width=max(1, scale // 3))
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
    """shapely (multi)polygon in image coords (y down) -> manifold CrossSection (y up).

    Each outline runs counter-clockwise and each hole clockwise (y up), so manifold's positive fill rule (the
    only one since manifold3d 4.0, which dropped FillRule) cuts the holes, on 3.x as on 4.x."""
    from manifold3d import CrossSection
    from shapely.affinity import scale
    from shapely.geometry.polygon import orient
    contours = []
    for g in getattr(geom, "geoms", [geom]):
        if g.geom_type != "Polygon" or g.area < 0.5:
            continue
        g = orient(scale(g, 1.0, -1.0, origin=(0, 0)), sign=1.0)
        contours.append(list(g.exterior.coords)[:-1])
        contours += [list(h.coords)[:-1] for h in g.interiors]
    return CrossSection(contours)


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


def _line_bodies(g, keyholes):
    """Black (strokes + frame) and white (mesh) bodies for line art. They touch but never overlap."""
    from manifold3d import Manifold
    from shapely.ops import unary_union
    black = (Manifold.extrude(_cs(unary_union([g["lines"], g["frame"]])), LINE_T)
             + Manifold.extrude(_cs(g["frame"]), FRAME_T - LINE_T + 0.01).translate((0, 0, LINE_T - 0.01)))
    if keyholes is not None:
        black = black - keyholes
    white = (Manifold.extrude(_cs(g["white_front"]), LINE_T + 0.01)
             + Manifold.extrude(_cs(g["white_back"]), LATTICE_T - LINE_T).translate((0, 0, LINE_T)))
    return {"_black": black, "_white": white}


def build_parts(la: Image.Image, settings: dict, spec: dict, order_label: str = "honeycomb") -> tuple[dict, Image.Image, dict]:
    """Return ({file name: STL bytes}, preview image, stats) for one order: each part is sliced on its own plate.
    Line art and black & white have two parts per panel, <label>..._black.stl and <label>..._white.stl, printed
    as one object. Every piece has its keyholes; the desk stand is a product of its own (make_stand, #336)."""
    import trimesh
    from shapely.geometry import box
    from shapely.ops import unary_union

    s = clean_settings(settings)
    aw, ah = spec["art"]
    if s["style"] in ("line", "duo") and la.mode != "RGBA":
        la = upgrade_prepared(la)  # a prepared image from before line art: add its ink
    if s["style"] == "duo":
        cells = make_cells(la, s, spec)
        black, subj = colour_map(la, s, spec)
        g = duo_geometry(cells, black, spec)
        dropped, frame = g.pop("dropped"), g["frame"]
        preview = render_duo_preview(g["geom"], frame, spec, black, subj)
        bodies = lambda gg, k: _duo_bodies(gg, k)  # noqa: E731
    elif s["style"] == "line":
        cells = mesh_cells(spec, s["mesh"])
        g = line_geometry(line_mask(la, s, spec), cells, spec)
        dropped, frame = g.pop("dropped"), g["frame"]
        preview = render_preview(unary_union([g["lines"], frame]), spec, white=g["white_back"])
        bodies = lambda gg, k: _line_bodies(gg, k)  # noqa: E731
    else:
        cells = make_cells(la, s, spec)
        geom, frame, dropped = lattice_geometry(cells, spec)
        g = {"geom": geom, "frame": frame}
        preview = render_preview(geom, spec)
        bodies = lambda gg, k: {"": _body(gg["geom"], gg["frame"], k)}  # noqa: E731
    keys = find_keyholes(spec, frame)
    ox, oy = spec["origin"]
    ow, oh = spec["outer"]
    clip = lambda b: {k: v.intersection(b) for k, v in g.items()}  # noqa: E731

    files = {}

    def add(name, parts, shift=(0, 0, 0)):
        for suffix, man in parts.items():
            mesh = _to_trimesh(man)
            mesh.apply_translation(shift)
            files[f"{order_label}{name}{suffix}.stl"] = mesh

    if spec["panels"] == 1:
        add("", bodies(g, _cutters(keys)))
    elif spec["split"] == "h":
        cut = ah / 2
        add("_panel_top", bodies(clip(box(ox - 1, oy - 1, ox + ow + 1, cut)), _cutters(keys)))
        add("_panel_bottom", bodies(clip(box(ox - 1, cut, ox + ow + 1, oy + oh + 1)), None), (0, cut, 0))
    else:
        cut = aw / 2
        lk = [k for k in keys if k[0] < cut]
        rk = [k for k in keys if k[0] >= cut]
        add("_panel_left", bodies(clip(box(ox - 1, oy - 1, cut, oy + oh + 1)), _cutters(lk)))
        add("_panel_right", bodies(clip(box(cut, oy - 1, ox + ow + 1, oy + oh + 1)), _cutters(rk)), (-cut, 0, 0))
    if spec["panels"] == 2:
        files[f"{order_label}_joiner_x2.stl"] = trimesh.creation.box(extents=(9, 60, 2.0))

    stats = {"style": s["style"], "cells": len(cells), "loose_bits_removed": dropped, "outer_mm": list(spec["outer"]),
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


def make_stand(spec: dict):
    """Desk stand as a manifold: tapered rounded plinth with a tilted slot shaped like the bottom
    of this frame (straight for rectangles, V for pointy hexagons, curved for circles)."""
    from manifold3d import CrossSection, JoinType, Manifold
    from shapely.affinity import translate
    from shapely.geometry import Polygon, box
    from shapely.geometry.polygon import orient

    L, D = stand_size(spec)
    r = 6.0
    # 48 segments round each corner: positional, as manifold3d 4.0 renamed circular_segments to quality
    base_cs = CrossSection.square((L - 2 * r, D - 2 * r), True).offset(r, JoinType.Round, 2.0, 48)
    base = Manifold.extrude(base_cs, STAND_H, scale_top=((L - 2 * STAND_TAPER) / L, (D - 2 * STAND_TAPER) / D))

    outer = Polygon([(x, -y) for x, y in spec["outer_poly"]])          # frame outline, y up
    x0, y0, x1, _ = outer.bounds
    band = outer.intersection(box(x0 - 1, y0 - 1, x1 + 1, y0 + STAND_SINK + STAND_H)).buffer(STAND_CLEAR, join_style=2)
    band = translate(band, -(x0 + x1) / 2, -y0)                        # bottom centre at the origin
    band = max(getattr(band, "geoms", [band]), key=lambda p: p.area)
    t = FRAME_T + 2 * STAND_CLEAR
    band = orient(band, 1.0)                                            # counter-clockwise = solid
    cutter = Manifold.extrude(CrossSection([list(band.exterior.coords)[:-1]]), t).translate((0, 0, -t / 2))
    # frame plane (x, y up, z thickness) -> world (X, Z up, Y depth), then lean back
    cutter = cutter.rotate((90, 0, 0)).rotate((-STAND_TILT, 0, 0))
    lowest = cutter.bounding_box()[2]
    slot_y = -D / 2 + D * 0.36
    cutter = cutter.translate((0, slot_y, STAND_H - STAND_SINK * math.cos(math.radians(STAND_TILT)) - lowest))
    return base - cutter


def _duo_bodies(g, keyholes):
    """Black lattice + frame, with the white cap (front CAP_T mm) cut out of it, and the cap itself."""
    from manifold3d import Manifold
    black = _body(g["geom"], g["frame"], keyholes)
    out = {"_black": black}
    if not g["cap"].is_empty and g["cap"].area > 0.5:
        cap = Manifold.extrude(_cs(g["cap"]), CAP_T)
        out = {"_black": black - cap, "_white": cap}
    return out


def build_package(la: Image.Image, settings: dict, spec: dict, order_label: str = "honeycomb") -> tuple[bytes, Image.Image, dict]:
    """Return (zip bytes, preview image, stats) for one order."""
    parts, preview, stats = build_parts(la, settings, spec, order_label)
    return package(parts, preview, stats, spec), preview, stats


SHAPE_NAMES = {"rect": "rectangle", "hexagon": "hexagon", "circle": "circle/oval"}


def _readme(spec, s, stats):
    frame = (f"Frame: {spec.get('label') or ''} {SHAPE_NAMES[spec['shape']]}, {spec['orient']}, "
             f"{spec['outer'][0]:.0f} x {spec['outer'][1]:.0f} mm.")
    if s.get("style") == "duo":
        lines = [
            "Mr. ST Makes - black & white honeycomb", "",
            f"{frame} Detail {s['detail']} ({DETAIL_CELL[s['detail']]} mm face cells).", "",
            "Print (Bambu Studio, Bambu Lab A1 with AMS lite), two colours:",
            "- Import the *_black.stl and *_white.stl of a piece together and answer Yes to",
            "  'Load as a single object with multiple parts'. Set the black part to black PLA",
            "  and the white part to white PLA (matte looks best). Front face is on the bed (z = 0).",
            f"- White is only the front {CAP_T} mm of the honeycomb (the light areas); everything behind it",
            "  is black. So colour changes happen in the first 4 layers only.",
            "- 0.4 mm nozzle, 0.2 mm layers, Arachne walls with Detect thin walls on, 2 walls, 15% infill, no supports.",
        ]
    elif s.get("style") == "line":
        lines = [
            "Mr. ST Makes - line art on honeycomb", "",
            f"{frame} Line art, {s['mesh']:g} mm white mesh.", "",
            "Print (Bambu Studio, Bambu Lab A1 with AMS lite), two colours:",
            "- Import the *_black.stl and *_white.stl of a piece together and answer Yes to",
            "  'Load as a single object with multiple parts'. Set the black part to black PLA",
            "  and the white part to white PLA (matte looks best). Front face is on the bed (z = 0).",
            f"- Black: frame + strokes (front {LINE_T} mm). White: mesh around the strokes and a",
            f"  backing under every stroke up to {LATTICE_T} mm, which holds the drawing together.",
            "- Colour changes only happen in the first ~13 layers; keep the prime tower on.",
            "- 0.4 mm nozzle, 0.2 mm layers, Arachne walls with Detect thin walls on, 2 walls, 15% infill, no supports.",
        ]
    else:
        lines = [
            "Mr. ST Makes - honeycomb wall art", "",
            f"{frame} Detail {s['detail']} ({DETAIL_CELL[s['detail']]} mm face cells).", "",
            "Print (Bambu Studio, Bambu Lab A1):",
            "- One colour: black PLA (matte looks best). Front face is already on the bed (z = 0).",
            "- 0.4 mm nozzle, 0.2 mm layers, Arachne walls with Detect thin walls on, 2 walls, 15% infill, no supports.",
        ]
    lines += [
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
