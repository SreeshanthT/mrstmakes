import { describe, expect, it } from 'vitest'
import type { Art, EngineNumbers, Spec } from '../../../web-shared/honeycomb/cells'
import { buildPiece, triangles } from './piece3d'

const spec: Spec = {
  art: [60, 80],
  art_poly: [[0, 0], [60, 0], [60, 80], [0, 80]],
  outer_poly: [[-12, -12], [72, -12], [72, 92], [-12, 92]],
  origin: [-12, -12],
  outer: [84, 104],
  panels: 1,
  split: 'v',
}
const E = { lattice_t: 2.5, frame_t: 6, line_t: 1.6, cap_t: 0.8 } as EngineNumbers

const part = (parts: ReturnType<typeof buildPiece>, name: string) => parts.find((p) => p.name === name)!

describe('the 3D piece (#368)', () => {
  it('builds the frame and a ring or solid hexagon per cell in the art, centred', () => {
    const art: Art = { style: 'honeycomb', cells: [
      { x: 10, y: 10, ro: 2, ri: 1.2 }, // a ring: 6 front quads, 6 outer and 6 inner walls = 36 triangles
      { x: 20, y: 10, ro: 2, ri: 0 }, // solid: 6 front triangles, 6 walls = 18
      { x: -5, y: 10, ro: 2, ri: 1 }, // outside the art: left out
    ] }
    const parts = buildPiece(art, spec, E)
    expect(parts.map((p) => p.name)).toEqual(['frame', 'lattice'])
    expect(triangles(part(parts, 'lattice'))).toBe(36 + 18)
    expect(triangles(part(parts, 'frame'))).toBeGreaterThan(0)
    const box = part(parts, 'frame').geometry
    box.computeBoundingBox()
    expect(box.boundingBox!.min.x).toBeCloseTo(-42, 5) // centred: the 84 mm frame from -42 to 42
    expect(box.boundingBox!.max.z).toBeCloseTo(6, 5) // frame_t
  })

  it('keeps a cell that only touches the art, so the edge has no gap', () => {
    const art: Art = { style: 'honeycomb', cells: [{ x: -1, y: 40, ro: 2, ri: 0 }] } // centre just outside the art
    expect(triangles(part(buildPiece(art, spec, E), 'lattice'))).toBe(18)
  })

  it('puts line art strokes in front of the white mesh, one box per run of squares', () => {
    const on = new Uint8Array(8 * 4)
    on.set([1, 1, 1, 0, 0, 1, 0, 0], 0) // row 0: two runs
    const art: Art = { style: 'line', cells: [{ x: 10, y: 10, ro: 2, ri: 1 }], mask: { nx: 8, ny: 4, g: 0.25, on } }
    const parts = buildPiece(art, spec, E)
    expect(parts.map((p) => [p.name, p.color])).toEqual([['frame', '#1b1b1b'], ['mesh', '#f1f0ec'], ['strokes', '#1b1b1b']])
    expect(triangles(part(parts, 'strokes'))).toBe(2 * 10) // a box: front and four walls
    const strokes = part(parts, 'strokes').geometry
    strokes.computeBoundingBox()
    expect(strokes.boundingBox!.max.z).toBeGreaterThan(2.5) // proud of the mesh's front
  })

  it('colours black & white from its colour map, black where the map says so', () => {
    const black = new Uint8Array(60 * 80)
    black.fill(1, 0, 60 * 40) // the top half of the art is black (1 pixel per mm here)
    const map = { w: 60, h: 80, ppm: 1, black, subject: new Uint8Array(60 * 80).fill(1) }
    const art: Art = { style: 'duo', cells: [{ x: 10, y: 10, ro: 2, ri: 0 }, { x: 10, y: 70, ro: 2, ri: 0 }], map }
    const lattice = part(buildPiece(art, spec, E), 'lattice')
    expect(lattice.color).toBeNull()
    const colours = lattice.geometry.getAttribute('color')
    const first = [colours.getX(0), colours.getY(0), colours.getZ(0)]
    expect(first[0]).toBeLessThan(0.1) // the top cell's front: black
    const fronts = Array.from({ length: colours.count }, (_, i) => colours.getX(i)).filter((v) => v > 0.5)
    // only the lower cell is white: its 6 front triangles and its 0.8 mm cap's 6 wall quads (12 triangles)
    expect(fronts.length).toBe((6 + 12) * 3)
  })
})
