import * as THREE from 'three'
import type { Art, Cell, ColourMap, EngineNumbers, LineMask, Point, Spec } from '../../../web-shared/honeycomb/cells'

/**
 * A honeycomb piece in 3D, built from the same cells the 2D preview draws (#368), at the engine's thicknesses: the
 * frame (`frame_t`), the lattice (`lattice_t`), line art's black strokes in front of its white mesh (`line_t`), and
 * black & white's colour cap on the lattice's front (`cap_t`, coloured from its colour map). Millimetres; the piece
 * lies in the XY plane, its front towards +Z, centred on the origin. One merged geometry per colour (or one with
 * vertex colours), so a large frame of thousands of cells stays a handful of draw calls. The keyholes, the frame's lip
 * and the panel seam are left out: this is a preview, the parts file is the print.
 */
export interface PiecePart {
  name: 'frame' | 'lattice' | 'strokes' | 'mesh'
  geometry: THREE.BufferGeometry
  /** a plain colour, or null when the geometry carries vertex colours (black & white's lattice) */
  color: string | null
}

export const INK = '#1b1b1b'
export const WHITE = '#f1f0ec'
const INK_RGB = new THREE.Color(INK)
const WHITE_RGB = new THREE.Color(WHITE)

/** Six corners of a hexagon of radius 1, as the engine draws them (pointy sides, first corner at 30°). */
const HEX: Point[] = Array.from({ length: 6 }, (_, i) => {
  const a = Math.PI / 6 + (Math.PI / 3) * i
  return [Math.cos(a), Math.sin(a)]
})

/** Triangles as flat position (and optional colour) lists; the y axis is flipped (the engine's y runs down). */
class Mesh {
  pos: number[] = []
  col: number[] = []

  tri(a: number[], b: number[], c: number[], colour?: THREE.Color) {
    this.pos.push(a[0], -a[1], a[2], b[0], -b[1], b[2], c[0], -c[1], c[2])
    if (colour) for (let i = 0; i < 3; i++) this.col.push(colour.r, colour.g, colour.b)
  }

  quad(a: number[], b: number[], c: number[], d: number[], colour?: THREE.Color) {
    this.tri(a, b, c, colour)
    this.tri(a, c, d, colour)
  }

  /** A wall standing on the edge p→q from z0 to z1. */
  wall(p: Point, q: Point, z0: number, z1: number, colour?: THREE.Color) {
    this.quad([p[0], p[1], z0], [q[0], q[1], z0], [q[0], q[1], z1], [p[0], p[1], z1], colour)
  }

  geometry(): THREE.BufferGeometry {
    const g = new THREE.BufferGeometry()
    g.setAttribute('position', new THREE.Float32BufferAttribute(this.pos, 3))
    if (this.col.length) g.setAttribute('color', new THREE.Float32BufferAttribute(this.col, 3))
    g.computeVertexNormals()
    return g
  }
}

function inside(poly: Point[], x: number, y: number): boolean {
  let hit = false
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i]
    const [xj, yj] = poly[j]
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) hit = !hit
  }
  return hit
}

/** The colour of black & white's cap at a point: black where its colour map says so, else white. */
function capColour(map: ColourMap, x: number, y: number): THREE.Color {
  const mx = Math.floor(x * map.ppm)
  const my = Math.floor(y * map.ppm)
  const on = mx >= 0 && mx < map.w && my >= 0 && my < map.h && map.black[my * map.w + mx] === 1
  return on ? INK_RGB : WHITE_RGB
}

/** Cells that touch the art; the part of one at the edge that overhangs runs into the frame's solid (6 mm deep, so
 * hidden), as the print's is cut by it. Black & white's `cap` is its coloured front layer, `cap.t` thick: the fronts
 * take the colour map's colour, the walls are black below the cap and coloured within it. */
function addCells(mesh: Mesh, cells: Cell[], spec: Spec, t: number, cap?: { map: ColourMap; t: number }) {
  for (const c of cells) {
    const outer = HEX.map(([dx, dy]) => [c.x + c.ro * dx, c.y + c.ro * dy] as Point)
    if (!inside(spec.art_poly, c.x, c.y) && !outer.some(([x, y]) => inside(spec.art_poly, x, y))) continue
    const inner = c.ri > 0 ? HEX.map(([dx, dy]) => [c.x + c.ri * dx, c.y + c.ri * dy] as Point) : null
    const top = cap ? capColour(cap.map, c.x, c.y) : undefined
    const side = cap ? INK_RGB : undefined
    const below = cap ? Math.max(0, t - cap.t) : t // walls: black up to the cap, its colour within it
    for (let i = 0; i < 6; i++) {
      const a = outer[i]
      const b = outer[(i + 1) % 6]
      if (inner) {
        const ia = inner[i]
        const ib = inner[(i + 1) % 6]
        // the front of the ring between this side's outer and inner edges (its own colour where the map changes)
        const ring = cap ? capColour(cap.map, (a[0] + b[0] + ia[0] + ib[0]) / 4, (a[1] + b[1] + ia[1] + ib[1]) / 4) : top
        mesh.quad([a[0], a[1], t], [b[0], b[1], t], [ib[0], ib[1], t], [ia[0], ia[1], t], ring)
        mesh.wall(ib, ia, 0, below, side)
        if (cap) mesh.wall(ib, ia, below, t, ring)
      } else {
        mesh.tri([c.x, c.y, t], [a[0], a[1], t], [b[0], b[1], t], top)
      }
      mesh.wall(a, b, 0, below, side)
      if (cap) mesh.wall(a, b, below, t, top)
    }
  }
}

/** Line art's strokes: each row's runs of black squares in the art as boxes, standing proud of the white mesh. */
function addStrokes(mesh: Mesh, mask: LineMask, spec: Spec, z0: number, z1: number) {
  const { nx, ny, g, on } = mask
  // a round or six-sided art clips the strokes, as the 2D drawing does
  const rect = spec.art_poly.length === 4
  const black = (i: number, j: number) =>
    on[j * nx + i] === 1 && (rect || inside(spec.art_poly, (i + 0.5) * g, (j + 0.5) * g))
  for (let j = 0; j < ny; j++) {
    let i = 0
    while (i < nx) {
      if (!black(i, j)) {
        i++
        continue
      }
      const start = i
      while (i < nx && black(i, j)) i++
      const x0 = start * g
      const x1 = i * g
      const y0 = j * g
      const y1 = (j + 1) * g
      mesh.quad([x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1])
      mesh.wall([x0, y0], [x1, y0], z0, z1)
      mesh.wall([x1, y0], [x1, y1], z0, z1)
      mesh.wall([x1, y1], [x0, y1], z0, z1)
      mesh.wall([x0, y1], [x0, y0], z0, z1)
    }
  }
}

/** The frame: the outer outline less the art, as a solid `frame_t` deep. */
function frameGeometry(spec: Spec, depth: number): THREE.BufferGeometry {
  const shape = new THREE.Shape(spec.outer_poly.map(([x, y]) => new THREE.Vector2(x, -y)))
  shape.holes.push(new THREE.Path(spec.art_poly.map(([x, y]) => new THREE.Vector2(x, -y))))
  return new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: 1 })
}

export function buildPiece(art: Art, spec: Spec, E: EngineNumbers): PiecePart[] {
  const lattice = E.lattice_t
  const parts: PiecePart[] = [{ name: 'frame', geometry: frameGeometry(spec, E.frame_t), color: INK }]
  const cells = new Mesh()
  if (art.style === 'duo') {
    addCells(cells, art.cells, spec, lattice, { map: art.map, t: E.cap_t ?? 0.8 })
    parts.push({ name: 'lattice', geometry: cells.geometry(), color: null })
  } else if (art.style === 'line') {
    addCells(cells, art.cells, spec, lattice)
    parts.push({ name: 'mesh', geometry: cells.geometry(), color: WHITE })
    const strokes = new Mesh()
    const t = E.line_t ?? 1.6
    addStrokes(strokes, art.mask, spec, lattice - t, lattice + 0.02) // a hair proud, so the front never flickers
    parts.push({ name: 'strokes', geometry: strokes.geometry(), color: INK })
  } else {
    addCells(cells, art.cells, spec, lattice)
    parts.push({ name: 'lattice', geometry: cells.geometry(), color: INK })
  }
  // centred on the origin, so the camera orbits the middle of the piece
  const [ox, oy] = spec.origin
  const [ow, oh] = spec.outer
  for (const p of parts) p.geometry.translate(-(ox + ow / 2), oy + oh / 2, 0)
  return parts
}

/** How many triangles a part has. */
export function triangles(part: PiecePart): number {
  const pos = part.geometry.getAttribute('position')
  return part.geometry.index ? part.geometry.index.count / 3 : pos.count / 3
}
