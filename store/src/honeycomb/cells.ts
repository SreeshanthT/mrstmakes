/**
 * Honeycomb lattice cells: the browser's copy of backend/apps/honeycomb/engine.py (make_cells, cell_stats), so
 * the live preview and the instant estimate match what gets printed. Keep the rules identical: the parity test
 * (cells.parity.test.ts) runs the engine's fixtures through this file (docs/honeycomb.md).
 */

const R3 = Math.sqrt(3)
const C30 = Math.cos(Math.PI / 6)
const HEX_AREA = (3 * R3) / 2 // area of a hexagon of circumradius 1

/** The prepared photo: L = tone 0..1, A = subject (1) or background (0), row by row. */
export interface Prepared {
  w: number
  h: number
  L: Float32Array
  A: Uint8Array
}

export interface Settings {
  orient: 'portrait' | 'landscape'
  detail: number
  brightness: number
  contrast: number
  zoom: number
  panx: number
  pany: number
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

/** The prepared PNG's pixels (RGBA, as a canvas or pngjs gives them) as tone and subject mask. */
export function preparedFromRGBA(data: Uint8Array | Uint8ClampedArray, w: number, h: number): Prepared {
  const n = w * h
  const L = new Float32Array(n)
  const A = new Uint8Array(n)
  for (let i = 0; i < n; i++) {
    L[i] = data[i * 4] / 255
    A[i] = data[i * 4 + 3] > 127 ? 1 : 0
  }
  return { w, h, L, A }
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
        if (sub) {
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

/** Draw the piece (frame and lattice) in black; `k` is canvas pixels per mm; the seam marks two-panel pieces. */
export function draw(
  ctx: CanvasRenderingContext2D,
  cells: Cell[],
  spec: Spec,
  k: number,
  opts: { ink?: string; seam?: boolean } = {},
) {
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
  for (const c of cells) {
    hexPath(ctx, c.x, c.y, c.ro + 0.01, k, false)
    if (c.ri > 0) hexPath(ctx, c.x, c.y, c.ri, k, true)
  }
  ctx.fill('nonzero')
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

/** The pan a drag of (dx, dy) mm moves the face by, clamped to the photo's overflow (-1..1). */
export function panBy(img: Prepared, spec: Spec, s: Settings, start: { panx: number; pany: number }, dxMm: number,
  dyMm: number): { panx: number; pany: number } {
  const [aw, ah] = spec.art
  const k = Math.max(aw / img.w, ah / img.h) * s.zoom
  const spanX = Math.max(1e-6, (img.w * k - aw) / 2)
  const spanY = Math.max(1e-6, (img.h * k - ah) / 2)
  const clamp = (v: number) => Math.max(-1, Math.min(1, v))
  return { panx: clamp(start.panx + dxMm / spanX), pany: clamp(start.pany + dyMm / spanY) }
}
