import { describe, expect, it } from 'vitest'
import { cellStats, meshCells, type Spec } from '../../../web-shared/honeycomb/cells'
import { fromPng } from '../../../web-shared/honeycomb/prepared'

/** The panel reads the store's honeycomb engine from web-shared/ (#367): one copy for both apps. */
const spec: Spec = {
  art: [100, 120],
  art_poly: [[0, 0], [100, 0], [100, 120], [0, 120]],
  outer_poly: [[-10, -10], [110, -10], [110, 130], [-10, 130]],
  origin: [-10, -10],
  outer: [120, 140],
  panels: 1,
  split: 'v',
}

describe('the shared honeycomb engine', () => {
  it('draws the cells of a frame', () => {
    const cells = meshCells(spec, 4.5, { bg_wall: 0.45 })
    const stats = cellStats(cells, spec)
    expect(stats.cells).toBeGreaterThan(100)
    expect(stats.frame_mm2).toBe(120 * 140 - 100 * 120)
  })

  it('reads a decoded prepared photo', () => {
    const prepared = fromPng({ width: 2, height: 1, channels: 2, depth: 8, data: [200, 0, 50, 255] })
    expect(prepared.L[0]).toBeCloseTo(200 / 255, 6)
    expect(Array.from(prepared.A)).toEqual([0, 1])
    expect(prepared.I).toBeUndefined() // grey and mask only: no line-art ink
  })
})
