import { encode } from 'fast-png'
import { describe, expect, it } from 'vitest'
import { cellStats, panBy, type Settings, type Spec } from '../../../web-shared/honeycomb/cells'
import { decodePrepared } from './loadPrepared'

const rect = (w: number, h: number, frame: number): Spec => ({
  art: [w, h],
  art_poly: [[0, 0], [w, 0], [w, h], [0, h]],
  outer_poly: [[-frame, -frame], [w + frame, -frame], [w + frame, h + frame], [-frame, h + frame]],
  origin: [-frame, -frame],
  outer: [w + 2 * frame, h + 2 * frame],
  panels: 1,
  split: 'v',
})

describe('cellStats', () => {
  it('counts the cells inside the art, hexagon minus hole, the hole edges and the outline', () => {
    const spec = rect(100, 120, 10)
    const stats = cellStats([{ x: 50, y: 60, ro: 2, ri: 1.5 }, { x: -20, y: 60, ro: 2, ri: 1 }], spec)
    const hex = (r: number) => ((3 * Math.sqrt(3)) / 2) * r * r
    expect(stats.cells).toBe(1)
    expect(stats.lattice_mm2).toBeCloseTo(hex(2) - hex(1.5), 1)
    expect(stats.frame_mm2).toBe(120 * 140 - 100 * 120)
    expect(stats.wall_mm).toBeCloseTo(6 * 1.5 + 2 * (120 + 140), 1)
  })
})

describe('decodePrepared', () => {
  it('keeps the tone where the subject mask is empty (a canvas would black it out)', () => {
    // 2 x 1 LA: background (tone 200, mask 0) and subject (tone 50, mask 255)
    const png = encode({ width: 2, height: 1, channels: 2, depth: 8, data: new Uint8Array([200, 0, 50, 255]) })
    const prepared = decodePrepared(png)
    expect(prepared.L[0]).toBeCloseTo(200 / 255, 6)
    expect(Array.from(prepared.A)).toEqual([0, 1])
  })
})

describe('panBy', () => {
  const settings: Settings = { orient: 'portrait', detail: 4, brightness: 0, contrast: 1, zoom: 1, panx: 0, pany: 0 }

  it('leaves an axis without overflow alone, so a jittery drag does not change the piece', () => {
    // a photo of the art's own shape at zoom 1 overflows on neither axis
    const img = { w: 100, h: 120, L: new Float32Array(1), A: new Uint8Array(1) }
    expect(panBy(img, rect(100, 120, 10), settings, { panx: 0, pany: 0 }, 3, -2)).toEqual({ panx: 0, pany: 0 })
  })

  it('moves and clamps on an axis with overflow', () => {
    const wide = { w: 200, h: 120, L: new Float32Array(1), A: new Uint8Array(1) } // 100 mm of overflow sideways
    const moved = panBy(wide, rect(100, 120, 10), settings, { panx: 0, pany: 0 }, 25, 0)
    expect(moved.panx).toBeCloseTo(0.5, 6)
    expect(panBy(wide, rect(100, 120, 10), settings, { panx: 0.9, pany: 0 }, 50, 0).panx).toBe(1)
  })
})
