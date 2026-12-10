/**
 * Honeycomb lattice cells, line art and black & white: the browser's copy of backend/apps/honeycomb/engine.py
 * (make_cells, cell_stats; mesh_cells, line_threshold, line_mask, line_stats for the two-colour line art, #310;
 * the duo cells and colour_map for black & white, #328), so
 * the live preview and the instant estimate match what gets printed. Keep the rules identical: the parity tests
 * (store/src/honeycomb/*.parity.test.ts) run the engine's fixtures through this file (docs/honeycomb.md). Shared by
 * the store and the admin panel (#367): no npm imports here (web-shared/eslint.config.mjs refuses them).
 */

const R3 = Math.sqrt(3)
const C30 = Math.cos(Math.PI / 6)
const HEX_AREA = (3 * R3) / 2 // area of a hexagon of circumradius 1

/** The prepared photo: L = tone 0..1, A = subject (1) or background (0), I = line-art ink 0..255, row by row.
 * I is absent for a photo prepared before line art (a grey and mask image): it cannot be drawn as line art. */
export interface Prepared {
  w: number
  h: number
  L: Float32Array
  A: Uint8Array
  I?: Uint8Array
}

/** The honeycomb products (#327): the all-black honeycomb (an optional desk stand, #340), black & white, line art. */
export type Style = 'honeycomb' | 'duo' | 'line'

export interface Settings {
  orient: 'portrait' | 'landscape'
  detail: number
  brightness: number
  contrast: number
  zoom: number
  panx: number
  pany: number
  /** line art (#310); absent means the honeycomb */
  style?: Style
  lines?: number
  weight?: number
  mesh?: number
  /** black & white (#328): tone below this on the person turns the honeycomb black */
  dark?: number
}

/** The numbers the server sends with the options (engine.py constants). */
export interface EngineNumbers {
  detail_cell: Record<string, number>
  defaults: Settings
  limits: Record<string, [number, number]>
  min_wall: number
  bg_wall: number
  gamma: number
  dark_exp: number
  lattice_t: number
  frame_t: number
  /** line art (#309) */
  styles?: Style[]
  line_step?: number
  line_grow?: number
  line_min_area?: number
  line_t?: number
  /** black & white and the desk stand (#326) */
  duo_wall?: number
  duo_bg_wall?: number
  duo_solid_t?: number
  duo_ink?: number
  stand_h?: number
  stand_sink?: number
  stand_taper?: number
  /** the black & white front colour layer, mm (#368: the panel's 3D preview) */
  cap_t?: number
}

export type Point = [number, number]

/** One frame in one orientation (engine.make_spec). */
export interface Spec {
  art: [number, number]
  art_poly: Point[]
  outer_poly: Point[]
  origin: [number, number]
  outer: [number, number]
  panels: number
  split: 'v' | 'h'
}

export interface Cell {
  x: number
  y: number
  ro: number
  /** 0 = solid cell */
  ri: number
}

export interface CellStats {
  cells: number
  lattice_mm2: number
  frame_mm2: number
  wall_mm: number
}

function makeSampler(img: Prepared, aw: number, ah: number, s: Settings) {
  const k = Math.max(aw / img.w, ah / img.h) * s.zoom // mm per pixel
  const dw = img.w * k
  const dh = img.h * k
  const ox = (aw - dw) / 2 + (s.panx * (dw - aw)) / 2
  const oy = (ah - dh) / 2 + (s.pany * (dh - ah)) / 2
  const px = (x: number, y: number) => {
    const ix = Math.floor((x - ox) / k)
    const iy = Math.floor((y - oy) / k)
    return ix >= 0 && ix < img.w && iy >= 0 && iy < img.h ? iy * img.w + ix : -1
  }
  return {
    k,
    ox,
    oy,
    subject(x: number, y: number) {
      const i = px(x, y)
      return i >= 0 && img.A[i] === 1
    },
    lum(x: number, y: number, r: number) {
      let t = 0
      for (const dx of [-0.5, 0, 0.5]) {
        for (const dy of [-0.5, 0, 0.5]) {
          const i = px(x + dx * r, y + dy * r)
          t += i >= 0 ? img.L[i] : 1
        }
      }
      return t / 9
    },
  }
}

export function makeCells(img: Prepared, s: Settings, E: EngineNumbers, spec: Spec): Cell[] {
  const [aw, ah] = spec.art
  const sm = makeSampler(img, aw, ah, s)
  const dSub = E.detail_cell[String(s.detail)]
  const cells: Cell[] = []
  for (const [d, sub] of [[dSub * 3, false], [dSub, true]] as const) {
    const r0 = d / R3
    const vh = 1.5 * r0
    const a = d / 2
    for (let row = 0; row * vh <= ah + r0; row++) {
      const y = row * vh
      for (let x = row % 2 ? a : 0; x <= aw + a; x += d) {
        if (sm.subject(x, y) !== sub) continue
        let lw: number
        if (s.style === 'duo' && E.duo_wall !== undefined) {
          // black & white: even walls, the tone is carried by colour; solid only in the deepest shadows
          if (sub) {
            const t = Math.min(1, Math.max(0, (sm.lum(x, y, r0) - 0.5) * s.contrast + 0.5 + s.brightness))
            lw = t < (E.duo_solid_t ?? 0.08) ? a : E.duo_wall
          } else lw = E.duo_bg_wall ?? E.duo_wall
        } else if (sub) {
          let l = sm.lum(x, y, r0)
          l = Math.pow(Math.min(1, Math.max(0, (l - 0.5) * s.contrast + 0.5 + s.brightness)), E.gamma)
          const dark = Math.pow(1 - l, E.dark_exp)
          lw = Math.max(dark * a * 1.05, E.min_wall)
        } else lw = E.bg_wall
        cells.push({ x, y, ro: r0, ri: lw >= a * 0.92 ? 0 : r0 - lw / C30 })
      }
    }
  }
  return cells
}

function inside(poly: Point[], x: number, y: number): boolean {
  let hit = false
  const n = poly.length
  for (let i = 0; i < n; i++) {
    const [x1, y1] = poly[i]
    const [x2, y2] = poly[(i - 1 + n) % n]
    if (y1 > y !== y2 > y && x < ((x2 - x1) * (y - y1)) / (y2 - y1) + x1) hit = !hit
  }
  return hit
}

function area(poly: Point[]): number {
  let total = 0
  const n = poly.length
  for (let i = 0; i < n; i++) {
    const [x0, y0] = poly[(i - 1 + n) % n]
    const [x1, y1] = poly[i]
    total += x0 * y1 - x1 * y0
  }
  return Math.abs(total) / 2
}

function perimeter(poly: Point[]): number {
  let total = 0
  const n = poly.length
  for (let i = 0; i < n; i++) {
    const [x0, y0] = poly[(i - 1 + n) % n]
    const [x1, y1] = poly[i]
    total += Math.hypot(x1 - x0, y1 - y0)
  }
  return total
}

const round1 = (v: number) => Math.round(v * 10) / 10

/** engine.cell_stats: what the instant estimate needs, from the cells and the frame polygons only. */
export function cellStats(cells: Cell[], spec: Spec): CellStats {
  let lattice = 0
  let wall = 0
  let count = 0
  for (const c of cells) {
    if (!inside(spec.art_poly, c.x, c.y)) continue
    count++
    lattice += HEX_AREA * (c.ro * c.ro - c.ri * c.ri)
    wall += 6 * c.ri
  }
  return {
    cells: count,
    lattice_mm2: round1(lattice),
    frame_mm2: round1(area(spec.outer_poly) - area(spec.art_poly)),
    wall_mm: round1(wall + perimeter(spec.outer_poly)),
  }
}

function hexPath(ctx: CanvasRenderingContext2D, x: number, y: number, r: number, k: number, ccw: boolean) {
  for (let j = 0; j < 6; j++) {
    const i = ccw ? 5 - j : j
    const ang = Math.PI / 6 + (Math.PI / 3) * i
    const px = (x + r * Math.cos(ang)) * k
    const py = (y + r * Math.sin(ang)) * k
    if (j) ctx.lineTo(px, py)
    else ctx.moveTo(px, py)
  }
  ctx.closePath()
}

function signedArea(poly: Point[]): number {
  let total = 0
  for (let i = 0; i < poly.length; i++) {
    const [x1, y1] = poly[i]
    const [x2, y2] = poly[(i + 1) % poly.length]
    total += x1 * y2 - x2 * y1
  }
  return total
}

function polyPath(ctx: CanvasRenderingContext2D, pts: Point[], k: number, reverse: boolean) {
  const list = reverse ? pts.slice().reverse() : pts
  list.forEach(([x, y], i) => (i ? ctx.lineTo(x * k, y * k) : ctx.moveTo(x * k, y * k)))
  ctx.closePath()
}

/** The strokes painted at the canvas's own resolution along their smooth outline (strokeField), with a soft
 * one-pixel edge; null where there is no canvas. Cached per mask and scale: redrawing reads it again. */
const strokeCache = new WeakMap<LineMask, { k: number; canvas: HTMLCanvasElement | null }>()

function strokeCanvas(mask: LineMask, k: number, ink: [number, number, number]): HTMLCanvasElement | null {
  const hit = strokeCache.get(mask)
  if (hit && hit.k === k) return hit.canvas
  const W = Math.max(1, Math.ceil(mask.nx * mask.g * k))
  const H = Math.max(1, Math.ceil(mask.ny * mask.g * k))
  const c = document.createElement('canvas')
  c.width = W
  c.height = H
  const g = c.getContext('2d')
  if (!g) {
    strokeCache.set(mask, { k, canvas: null })
    return null
  }
  const field = strokeField(mask)
  const im = g.createImageData(W, H)
  const d = im.data
  // the field rises about 6/16 per grid square across an edge: a one-pixel ramp round the 0.5 level
  const sharp = (mask.g * k) / 0.375
  const cols = new Float64Array(W)
  for (let x = 0; x < W; x++) cols[x] = (x + 0.5) / (k * mask.g) - 0.5 + field.pad
  for (let y = 0; y < H; y++) {
    const v = (y + 0.5) / (k * mask.g) - 0.5 + field.pad
    for (let x = 0; x < W; x++) {
      const f = fieldAt(field, cols[x], v)
      if (f <= 0) continue
      const a = Math.min(1, Math.max(0, (f - 0.5) * sharp + 0.5))
      if (a <= 0) continue
      const o = (y * W + x) * 4
      d[o] = ink[0]
      d[o + 1] = ink[1]
      d[o + 2] = ink[2]
      d[o + 3] = Math.round(a * 255)
    }
  }
  g.putImageData(im, 0, 0)
  strokeCache.set(mask, { k, canvas: c })
  return c
}

/**
 * Draw the piece; `k` is canvas pixels per mm; the seam marks two-panel pieces. Honeycomb: frame and lattice in
 * black. Line art: the white mesh with a soft shadow, the black strokes over it, and the black frame. Black &
 * white: its colours per pixel, then the black frame.
 */
export function draw(
  ctx: CanvasRenderingContext2D,
  art: Art | Cell[],
  spec: Spec,
  k: number,
  opts: { ink?: string; white?: string; seam?: boolean } = {},
) {
  const piece: Art = Array.isArray(art) ? { style: 'honeycomb', cells: art } : art
  if (piece.style === 'duo') drawDuo(ctx, piece, spec, k)
  const cells = piece.cells
  const [aw, ah] = spec.art
  const [ox, oy] = spec.origin
  const [ow, oh] = spec.outer
  ctx.save()
  ctx.translate(-ox * k, -oy * k)
  ctx.fillStyle = opts.ink ?? '#141414'
  ctx.beginPath()
  polyPath(ctx, spec.outer_poly, k, false)
  // the opposite winding cuts the art area out of the frame
  polyPath(ctx, spec.art_poly, k, Math.sign(signedArea(spec.art_poly)) === Math.sign(signedArea(spec.outer_poly)))
  ctx.fill('nonzero')
  ctx.save()
  ctx.beginPath()
  polyPath(ctx, spec.art_poly, k, false)
  ctx.clip()
  ctx.beginPath()
  // black & white's art area is already painted, pixel by pixel: no paths to build
  if (piece.style !== 'duo') {
    for (const c of cells) {
      hexPath(ctx, c.x, c.y, c.ro + 0.01, k, false)
      if (c.ri > 0) hexPath(ctx, c.x, c.y, c.ri, k, true)
    }
  }
  if (piece.style === 'duo') {
    // the art area is already painted, pixel by pixel
  } else if (piece.style === 'line') {
    ctx.save()
    ctx.fillStyle = opts.white ?? '#ffffff'
    ctx.shadowColor = 'rgba(60,58,54,.35)'
    ctx.shadowBlur = 0.5 * k
    ctx.shadowOffsetX = 0.4 * k
    ctx.shadowOffsetY = 0.7 * k
    ctx.fill('nonzero')
    ctx.restore()
    const m = piece.mask
    const strokes = strokeCanvas(m, k, [20, 20, 20])
    if (strokes) ctx.drawImage(strokes, 0, 0)
  } else ctx.fill('nonzero')
  ctx.restore()
  if (spec.panels === 2 && opts.seam) {
    ctx.strokeStyle = 'rgba(200,60,60,.75)'
    ctx.setLineDash([6, 6])
    ctx.lineWidth = 1
    ctx.beginPath()
    if (spec.split === 'v') {
      ctx.moveTo((aw / 2) * k, oy * k)
      ctx.lineTo((aw / 2) * k, (oy + oh) * k)
    } else {
      ctx.moveTo(ox * k, (ah / 2) * k)
      ctx.lineTo((ox + ow) * k, (ah / 2) * k)
    }
    ctx.stroke()
  }
  ctx.restore()
}

/** engine.mesh_cells: an even honeycomb of `d` mm (across flats) with background walls over the art box. */
export function meshCells(spec: Spec, d: number, E: Pick<EngineNumbers, 'bg_wall'>): Cell[] {
  const [aw, ah] = spec.art
  const r0 = d / R3
  const vh = 1.5 * r0
  const a = d / 2
  const ri = r0 - E.bg_wall / C30
  const cells: Cell[] = []
  for (let row = 0; row * vh <= ah + r0; row++) {
    for (let x = row % 2 ? a : 0; x <= aw + a; x += d) cells.push({ x, y: row * vh, ro: r0, ri })
  }
  return cells
}

/** engine.line_threshold: more lines, a lower ink level a grid square needs to be a stroke (0..255). */
export const lineThreshold = (lines: number) => Math.floor(255 * (0.8 - 0.65 * lines) + 0.5)

/** The strokes on the line_step grid: nx by ny squares, row by row, 1 = black (engine.line_mask). */
export interface LineMask {
  nx: number
  ny: number
  g: number
  on: Uint8Array
}

export type LineNumbers = Required<Pick<EngineNumbers, 'line_step' | 'line_grow' | 'line_min_area'>>

/**
 * engine.line_mask: sample the ink at each square's centre, keep squares at or above the threshold, drop
 * 8-connected specks under line_min_area, then grow every stroke by a disk of line_grow + weight.
 */
export function lineMask(img: Prepared, s: Settings, E: LineNumbers, spec: Spec): LineMask {
  const [aw, ah] = spec.art
  const g = E.line_step
  const nx = Math.ceil(aw / g)
  const ny = Math.ceil(ah / g)
  const n = nx * ny
  const ink = img.I
  const on = new Uint8Array(n)
  if (ink) {
    const sm = makeSampler(img, aw, ah, s)
    const thr = lineThreshold(s.lines ?? 0.7)
    const colPx = new Int32Array(nx)
    for (let i = 0; i < nx; i++) {
      const p = Math.floor(((i + 0.5) * g - sm.ox) / sm.k)
      colPx[i] = p >= 0 && p < img.w ? p : -1
    }
    for (let j = 0; j < ny; j++) {
      const py = Math.floor(((j + 0.5) * g - sm.oy) / sm.k)
      if (py < 0 || py >= img.h) continue
      const base = py * img.w
      for (let i = 0; i < nx; i++) if (colPx[i] >= 0 && ink[base + colPx[i]] >= thr) on[j * nx + i] = 1
    }
  }
  // drop 8-connected specks smaller than line_min_area
  const minCells = E.line_min_area / (g * g)
  const seen = new Uint8Array(n)
  const stack = new Int32Array(n)
  const comp = new Int32Array(n)
  for (let start = 0; start < n; start++) {
    if (!on[start] || seen[start]) continue
    let top = 0
    let cnt = 0
    stack[top++] = start
    seen[start] = 1
    while (top) {
      const c = stack[--top]
      comp[cnt++] = c
      const cy = (c / nx) | 0
      const cx = c - cy * nx
      for (let dy = -1; dy <= 1; dy++) {
        const y = cy + dy
        if (y < 0 || y >= ny) continue
        for (let dx = -1; dx <= 1; dx++) {
          const x = cx + dx
          if (x < 0 || x >= nx) continue
          const q = y * nx + x
          if (on[q] && !seen[q]) {
            seen[q] = 1
            stack[top++] = q
          }
        }
      }
    }
    if (cnt < minCells) for (let i = 0; i < cnt; i++) on[comp[i]] = 0
  }
  // grow by a disk: the disk is a stack of row spans; a square is on when the row dy away has a stroke within
  // that span's half-width (each square's distance to the nearest stroke in its own row, found once)
  const R = (E.line_grow + (s.weight ?? 0.1)) / g
  const rr = Math.ceil(R)
  const BIG = 65535
  const dist = new Uint16Array(n)
  for (let j = 0; j < ny; j++) {
    const row = j * nx
    let d = BIG
    for (let i = 0; i < nx; i++) {
      d = on[row + i] ? 0 : Math.min(BIG, d + 1)
      dist[row + i] = d
    }
    d = BIG
    for (let i = nx - 1; i >= 0; i--) {
      d = on[row + i] ? 0 : Math.min(BIG, d + 1)
      if (d < dist[row + i]) dist[row + i] = d
    }
  }
  const out = new Uint8Array(n)
  for (let dy = -rr; dy <= rr; dy++) {
    let hw = -1
    for (let dx = 0; dx <= rr; dx++) if (dx * dx + dy * dy <= R * R + 1e-9) hw = dx
    if (hw < 0) continue
    for (let j = Math.max(0, -dy); j < Math.min(ny, ny - dy); j++) {
      const so = (j + dy) * nx
      const to = j * nx
      for (let i = 0; i < nx; i++) if (dist[so + i] <= hw) out[to + i] = 1
    }
  }
  return { nx, ny, g, on: out }
}

/**
 * engine.line_stats' black_mm2: the stroke squares whose centre is inside the art, as the estimate needs. Row by
 * row: the art's edges are crossed once per row (the ray casting of `inside`, each square right of an odd number
 * of crossings), not once per square, so a large circle frame stays quick.
 */
export function lineStats(mask: LineMask, spec: Spec): { black_mm2: number } {
  const poly = spec.art_poly
  const n = poly.length
  let black = 0
  const xs: number[] = []
  for (let j = 0; j < mask.ny; j++) {
    const y = (j + 0.5) * mask.g
    xs.length = 0
    for (let e = 0; e < n; e++) {
      const [x1, y1] = poly[e]
      const [x2, y2] = poly[(e - 1 + n) % n]
      if (y1 > y !== y2 > y) xs.push(((x2 - x1) * (y - y1)) / (y2 - y1) + x1)
    }
    if (!xs.length) continue
    xs.sort((a, b) => a - b)
    const row = j * mask.nx
    for (let i = 0; i < mask.nx; i++) {
      if (!mask.on[row + i]) continue
      const x = (i + 0.5) * mask.g
      // inside when an odd number of crossings lie to the right (x < crossing), as `inside` counts them
      let right = 0
      for (let k = xs.length - 1; k >= 0 && x < xs[k]; k--) right++
      if (right % 2 === 1) black++
    }
  }
  return { black_mm2: round1(black * mask.g * mask.g) }
}

/** engine.SMOOTH_*: the stroke grid's blur, its empty border and how finely its outline is traced. */
export const SMOOTH = { kernel: [1, 4, 6, 4, 1], pad: 3, up: 4 }

/** engine.stroke_field: the grid blurred by SMOOTH.kernel with SMOOTH.pad empty squares round it. */
export interface StrokeField {
  w: number
  h: number
  pad: number
  f: Float32Array
}

export function strokeField(mask: LineMask): StrokeField {
  const pad = SMOOTH.pad
  const w = mask.nx + 2 * pad
  const h = mask.ny + 2 * pad
  const kern = SMOOTH.kernel.map((v) => v / SMOOTH.kernel.reduce((a, b) => a + b, 0))
  const r = (kern.length - 1) / 2
  const rows = new Float32Array(w * h)
  for (let j = 0; j < mask.ny; j++) {
    for (let i = 0; i < mask.nx; i++) {
      if (!mask.on[j * mask.nx + i]) continue
      const base = (j + pad) * w + i + pad
      for (let t = -r; t <= r; t++) rows[base + t] += kern[t + r]
    }
  }
  const f = new Float32Array(w * h)
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const v = rows[y * w + x]
      if (!v) continue
      for (let t = -r; t <= r; t++) {
        const yy = y + t
        if (yy >= 0 && yy < h) f[yy * w + x] += v * kern[t + r]
      }
    }
  }
  return { w, h, pad, f }
}

/** The field between square centres (u, v in field squares), as OpenCV's bilinear resize reads it: clamped at
 * the edges. */
export function fieldAt(F: StrokeField, u: number, v: number): number {
  let x0 = Math.floor(u)
  let fx = u - x0
  if (x0 < 0) {
    x0 = 0
    fx = 0
  } else if (x0 >= F.w - 1) {
    x0 = F.w - 1
    fx = 0
  }
  let y0 = Math.floor(v)
  let fy = v - y0
  if (y0 < 0) {
    y0 = 0
    fy = 0
  } else if (y0 >= F.h - 1) {
    y0 = F.h - 1
    fy = 0
  }
  const x1 = Math.min(x0 + 1, F.w - 1)
  const y1 = Math.min(y0 + 1, F.h - 1)
  const f = F.f
  const top = f[y0 * F.w + x0] * (1 - fx) + f[y0 * F.w + x1] * fx
  const bottom = f[y1 * F.w + x0] * (1 - fx) + f[y1 * F.w + x1] * fx
  return top * (1 - fy) + bottom * fy
}

/** engine.smooth_raster's count: the fine pixels (SMOOTH.up per square) inside the smooth outline. */
export function smoothCount(mask: LineMask): number {
  const F = strokeField(mask)
  const up = SMOOTH.up
  let n = 0
  for (let y = 0; y < F.h * up; y++) {
    const v = (y + 0.5) / up - 0.5
    for (let x = 0; x < F.w * up; x++) if (fieldAt(F, (x + 0.5) / up - 0.5, v) >= 0.5) n++
  }
  return n
}

/** What the preview draws: the honeycomb's cells, or line art's white mesh and black strokes. */
export type Art =
  | { style: 'honeycomb'; cells: Cell[] }
  | { style: 'line'; cells: Cell[]; mask: LineMask }
  | { style: 'duo'; cells: Cell[]; map: ColourMap }

export function buildArt(img: Prepared, s: Settings, E: EngineNumbers, spec: Spec): Art {
  if (s.style === 'line' && E.line_step && E.line_grow !== undefined && E.line_min_area !== undefined) {
    const numbers: LineNumbers = { line_step: E.line_step, line_grow: E.line_grow, line_min_area: E.line_min_area }
    return { style: 'line', cells: meshCells(spec, s.mesh ?? 4.5, E), mask: lineMask(img, s, numbers, spec) }
  }
  if (s.style === 'duo' && E.duo_wall !== undefined) {
    // the colour map is worked out once per picture, as the print's is; drawing only reads it
    return { style: 'duo', cells: makeCells(img, s, E, spec), map: colourMap(img, s, E, spec) }
  }
  return { style: 'honeycomb', cells: makeCells(img, { ...s, style: 'honeycomb' }, E, spec) }
}

/** engine.COLOUR_PPM: the colour map's pixels per mm. */
export const COLOUR_PPM = 6

/**
 * engine.colour_map: over the art box at `ppm` pixels per mm, which pixels are on the person and which are black
 * (on the person and darker than `dark`, or on an edge: ink at or above duo_ink). Row by row, 1 = yes. The tone is
 * worked out in float32 steps, as numpy does on the server, so the counts match the print exactly.
 */
export interface ColourMap {
  w: number
  h: number
  /** pixels per mm */
  ppm: number
  black: Uint8Array
  subject: Uint8Array
}

export function colourMap(img: Prepared, s: Settings, E: EngineNumbers, spec: Spec, ppm = COLOUR_PPM): ColourMap {
  const [aw, ah] = spec.art
  const sm = makeSampler(img, aw, ah, s)
  const w = Math.round(aw * ppm)
  const h = Math.round(ah * ppm)
  const black = new Uint8Array(w * h)
  const subject = new Uint8Array(w * h)
  const f = Math.fround
  const contrast = f(s.contrast)
  const lift = f(f(0.5))
  const brightness = f(s.brightness)
  const dark = f(s.dark ?? 0.36)
  const inkAt = E.duo_ink ?? 150
  const ink = img.I
  const col = new Int32Array(w)
  for (let i = 0; i < w; i++) col[i] = Math.floor(((i + 0.5) / ppm - sm.ox) / sm.k)
  for (let j = 0; j < h; j++) {
    const py = Math.floor(((j + 0.5) / ppm - sm.oy) / sm.k)
    if (py < 0 || py >= img.h) continue
    for (let i = 0; i < w; i++) {
      const px = col[i]
      if (px < 0 || px >= img.w) continue
      const p = py * img.w + px
      if (img.A[p] !== 1) continue
      const o = j * w + i
      subject[o] = 1
      const t = Math.min(1, Math.max(0, f(f(f(f(img.L[p] - lift) * contrast) + lift) + brightness)))
      if (t < dark || (ink !== undefined && ink[p] >= inkAt)) black[o] = 1
    }
  }
  return { w, h, ppm, black, subject }
}

const DUO = { white: [250, 249, 246], black: [20, 20, 20], subjectHole: [120, 118, 114], hole: [226, 224, 219] }

// one scratch canvas and image buffer, reused while the size stays the same (a drag redraws many times a second)
let scratch: { canvas: HTMLCanvasElement; g: CanvasRenderingContext2D; out: ImageData } | null = null

function scratchOf(W: number, H: number) {
  if (scratch && scratch.canvas.width === W && scratch.canvas.height === H) return scratch
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const g = canvas.getContext('2d', { willReadFrequently: true })
  if (!g) return null
  scratch = { canvas, g, out: g.createImageData(W, H) }
  return scratch
}

/**
 * Black & white on its wall (engine.render_duo_preview): white walls, black where the colour map is black, and
 * holes that show the wall, darker on the person (its wall is in shade). The colours come from the same colour map
 * the parity test checks against the server, read at its pixels per mm, as the server's preview reads it. Painted
 * over the art area of a scratch canvas the size of `ctx`'s, then laid on `ctx` without its transform.
 */
function drawDuo(ctx: CanvasRenderingContext2D, piece: Extract<Art, { style: 'duo' }>, spec: Spec, k: number) {
  const W = ctx.canvas.width
  const H = ctx.canvas.height
  if (!W || !H) return
  const sc = scratchOf(W, H)
  if (!sc) return
  const { g, out } = sc
  const [ox, oy] = spec.origin
  g.setTransform(1, 0, 0, 1, 0, 0)
  g.clearRect(0, 0, W, H)
  g.save()
  g.translate(-ox * k, -oy * k)
  g.fillStyle = 'rgb(0,0,255)' // blue: the art area
  g.beginPath()
  polyPath(g, spec.art_poly, k, false)
  g.fill()
  g.beginPath()
  polyPath(g, spec.art_poly, k, false)
  g.clip()
  g.fillStyle = 'rgb(255,0,255)' // red: the honeycomb's walls
  g.beginPath()
  for (const c of piece.cells) {
    hexPath(g, c.x, c.y, c.ro + 0.01, k, false)
    if (c.ri > 0) hexPath(g, c.x, c.y, c.ri, k, true)
  }
  g.fill('nonzero')
  g.restore()
  const src = g.getImageData(0, 0, W, H).data
  const o = out.data
  o.fill(0)
  const { map } = piece
  // each canvas column and row once: which colour-map column and row it reads
  const mapCol = new Int32Array(W)
  for (let px = 0; px < W; px++) mapCol[px] = Math.floor(((px + 0.5) / k + ox) * map.ppm)
  for (let py = 0; py < H; py++) {
    const my = Math.floor(((py + 0.5) / k + oy) * map.ppm)
    const rowOk = my >= 0 && my < map.h
    for (let px = 0; px < W; px++) {
      const j = (py * W + px) * 4
      if (src[j + 2] < 128) continue // outside the art: the frame is drawn over it
      const mx = mapCol[px]
      const m = rowOk && mx >= 0 && mx < map.w ? my * map.w + mx : -1
      const onPerson = m >= 0 && map.subject[m] === 1
      const c = src[j] > 127 ? (m >= 0 && map.black[m] ? DUO.black : DUO.white) : onPerson ? DUO.subjectHole : DUO.hole
      o[j] = c[0]
      o[j + 1] = c[1]
      o[j + 2] = c[2]
      o[j + 3] = 255
    }
  }
  g.putImageData(out, 0, 0)
  ctx.save()
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.drawImage(sc.canvas, 0, 0)
  ctx.restore()
}

/** engine.stand_size: the desk stand's length (left to right) and depth, in mm. */
export function standSize(spec: Spec): [number, number] {
  const [ow, oh] = spec.outer
  return [Math.min(Math.max(ow * 0.72, 100), 240), Math.min(Math.max(oh * 0.28, 60), 90)]
}

/** How far the desk stand shows below the frame, in mm (it sinks stand_sink into the plinth). */
export const standDrop = (E: EngineNumbers) => (E.stand_h ?? 16) - (E.stand_sink ?? 8)

/** The desk stand seen from the front (engine.render_preview with stand), under the piece: a tapered plinth the
 * frame sits stand_sink mm into. `k` is canvas pixels per mm; the canvas's top-left is the frame's. */
export function drawStand(ctx: CanvasRenderingContext2D, spec: Spec, E: EngineNumbers, k: number) {
  const [ow, oh] = spec.outer
  const [length] = standSize(spec)
  const sink = E.stand_sink ?? 8
  const taper = E.stand_taper ?? 2
  const cx = (ow / 2) * k
  const top = (oh - sink) * k
  const bottom = (oh + standDrop(E)) * k
  const tw = (length / 2 - taper) * k
  const bw = (length / 2) * k
  ctx.save()
  ctx.fillStyle = '#262626'
  ctx.beginPath()
  ctx.moveTo(cx - tw, top)
  ctx.lineTo(cx + tw, top)
  ctx.lineTo(cx + bw, bottom)
  ctx.lineTo(cx - bw, bottom)
  ctx.closePath()
  ctx.fill()
  ctx.strokeStyle = '#464646'
  ctx.lineWidth = Math.max(1, k / 3)
  ctx.beginPath()
  ctx.moveTo(cx - tw, top)
  ctx.lineTo(cx + tw, top)
  ctx.stroke()
  ctx.restore()
}

/** The pan a drag of (dx, dy) mm moves the face by, clamped to the photo's overflow (-1..1). */
export function panBy(img: Prepared, spec: Spec, s: Settings, start: { panx: number; pany: number }, dxMm: number,
  dyMm: number): { panx: number; pany: number } {
  const [aw, ah] = spec.art
  const k = Math.max(aw / img.w, ah / img.h) * s.zoom
  const spanX = (img.w * k - aw) / 2
  const spanY = (img.h * k - ah) / 2
  const clamp = (v: number) => Math.max(-1, Math.min(1, v))
  // an axis with (almost) no overflow cannot move: leave it, so a jittery drag does not change the settings
  return {
    panx: spanX > 0.5 ? clamp(start.panx + dxMm / spanX) : start.panx,
    pany: spanY > 0.5 ? clamp(start.pany + dyMm / spanY) : start.pany,
  }
}
