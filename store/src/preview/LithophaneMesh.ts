/**
 * The lithophane panel as a three.js geometry, from the heightmap (docs/05 "Lithophane geometry"): relief on
 * top (+Z), flat back at Z = 0, walls along the outline, each cell split into (a, c, b) and (b, c, d). For the
 * screen the grid is thinned (the price always uses the full model), so orbiting stays smooth on a phone.
 */
import { BufferAttribute, BufferGeometry } from 'three'

export const DISPLAY_MAX_POINTS = 300 // per side

export interface Grid {
  heightmap: Float64Array
  nx: number
  ny: number
  /** where each kept column and row sits, 0..1 across the panel (a thinned grid is not evenly spaced) */
  xAt?: Float64Array
  yAt?: Float64Array
}

/** Every `step`-th vertex in each direction, always keeping the last row and column, at most maxPoints. */
export function thin(grid: Grid, maxPoints = DISPLAY_MAX_POINTS): Grid {
  const longest = Math.max(grid.nx, grid.ny)
  const step = Math.max(1, Math.ceil(longest / (maxPoints - 1)))
  if (step === 1) return grid
  const pick = (n: number) => {
    const idx: number[] = []
    for (let i = 0; i < n; i += step) idx.push(i)
    if (idx[idx.length - 1] !== n) idx.push(n)
    return idx
  }
  const xs = pick(grid.nx)
  const ys = pick(grid.ny)
  const w = grid.nx + 1
  const out = new Float64Array(xs.length * ys.length)
  ys.forEach((y, j) => xs.forEach((x, i) => (out[j * xs.length + i] = grid.heightmap[y * w + x])))
  return {
    heightmap: out,
    nx: xs.length - 1,
    ny: ys.length - 1,
    xAt: Float64Array.from(xs, (x) => x / grid.nx),
    yAt: Float64Array.from(ys, (y) => y / grid.ny),
  }
}

/** The panel's geometry; `thickness` is a vertex attribute the backlit shader reads. Not centred. */
export function buildPanelGeometry(grid: Grid, widthMm: number, heightMm: number): BufferGeometry {
  const { heightmap, nx, ny } = grid
  const w = nx + 1
  const count = w * (ny + 1)
  const xOf = (i: number) => (grid.xAt ? grid.xAt[i] : i / nx) * widthMm
  const yOf = (j: number) => (1 - (grid.yAt ? grid.yAt[j] : j / ny)) * heightMm // row 0 is the top
  // the outline, walked so each wall faces outwards
  const ring: number[] = []
  for (let i = 0; i <= nx; i++) ring.push(i)
  for (let j = 1; j <= ny; j++) ring.push(j * w + nx)
  for (let i = nx - 1; i >= 0; i--) ring.push(ny * w + i)
  for (let j = ny - 1; j >= 0; j--) ring.push(j * w)
  const segments = ring.length - 1
  // front and back share nothing with the walls: the walls get their own vertices, so the edges stay crisp
  const total = count * 2 + segments * 4
  const positions = new Float32Array(total * 3)
  const thickness = new Float32Array(total)
  const put = (v: number, x: number, y: number, z: number, t: number) => {
    positions[v * 3] = x
    positions[v * 3 + 1] = y
    positions[v * 3 + 2] = z
    thickness[v] = t // the light passes the whole thickness, front, back or edge
  }
  for (let j = 0; j <= ny; j++) {
    for (let i = 0; i <= nx; i++) {
      const v = j * w + i
      const t = heightmap[v]
      put(v, xOf(i), yOf(j), t, t)
      put(count + v, xOf(i), yOf(j), 0, t)
    }
  }
  const index: number[] = []
  for (let j = 0; j < ny; j++) {
    for (let i = 0; i < nx; i++) {
      const a = j * w + i
      const b = a + 1
      const c = a + w
      const d = c + 1
      index.push(a, c, b, b, c, d) // front, facing +Z
      index.push(count + a, count + b, count + c, count + b, count + d, count + c) // back, facing -Z
    }
  }
  const xyOf = (v: number): [number, number] => [xOf(v % w), yOf(Math.floor(v / w))]
  for (let k = 0; k < segments; k++) {
    const p0 = ring[k]
    const p1 = ring[k + 1]
    const base = count * 2 + k * 4 // p0 top, p1 top, p0 bottom, p1 bottom
    const [x0, y0] = xyOf(p0)
    const [x1, y1] = xyOf(p1)
    put(base, x0, y0, heightmap[p0], heightmap[p0])
    put(base + 1, x1, y1, heightmap[p1], heightmap[p1])
    put(base + 2, x0, y0, 0, heightmap[p0])
    put(base + 3, x1, y1, 0, heightmap[p1])
    index.push(base + 2, base + 1, base + 3, base + 2, base, base + 1)
  }
  const geometry = new BufferGeometry()
  geometry.setAttribute('position', new BufferAttribute(positions, 3))
  geometry.setAttribute('thickness', new BufferAttribute(thickness, 1))
  geometry.setIndex(index)
  geometry.computeVertexNormals()
  geometry.computeBoundingBox()
  return geometry
}
