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
}

/** Every `step`-th vertex in each direction (always keeping the last row and column, so the size holds). */
export function thin(grid: Grid, maxPoints = DISPLAY_MAX_POINTS): Grid {
  const step = Math.max(1, Math.ceil(Math.max(grid.nx + 1, grid.ny + 1) / maxPoints))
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
  return { heightmap: out, nx: xs.length - 1, ny: ys.length - 1 }
}

/** The panel's geometry; `thickness` is a vertex attribute the backlit shader reads. Not centred. */
export function buildPanelGeometry(grid: Grid, widthMm: number, heightMm: number): BufferGeometry {
  const { heightmap, nx, ny } = grid
  const w = nx + 1
  const count = w * (ny + 1)
  const positions = new Float32Array(count * 2 * 3)
  const thickness = new Float32Array(count * 2)
  for (let j = 0; j <= ny; j++) {
    for (let i = 0; i <= nx; i++) {
      const v = j * w + i
      const x = (i * widthMm) / nx
      const y = ((ny - j) * heightMm) / ny // row 0 is the top of the picture
      const t = heightmap[v]
      positions.set([x, y, t], v * 3) // front
      positions.set([x, y, 0], (count + v) * 3) // back
      thickness[v] = t
      thickness[count + v] = t // the light passes the whole thickness, front or back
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
  // walls: walk the outline so each faces outwards
  const ring: number[] = []
  for (let i = 0; i <= nx; i++) ring.push(i)
  for (let j = 1; j <= ny; j++) ring.push(j * w + nx)
  for (let i = nx - 1; i >= 0; i--) ring.push(ny * w + i)
  for (let j = ny - 1; j >= 0; j--) ring.push(j * w)
  for (let k = 0; k < ring.length - 1; k++) {
    const p0 = ring[k]
    const p1 = ring[k + 1]
    index.push(count + p0, p1, count + p1, count + p0, p0, p1)
  }
  const geometry = new BufferGeometry()
  geometry.setAttribute('position', new BufferAttribute(positions, 3))
  geometry.setAttribute('thickness', new BufferAttribute(thickness, 1))
  geometry.setIndex(index)
  geometry.computeVertexNormals()
  geometry.computeBoundingBox()
  return geometry
}
