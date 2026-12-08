/**
 * Black & white parity with the server (#328): the engine's duo fixtures (backend/apps/honeycomb/tests/fixtures/
 * duo.json, written by `manage.py export_honeycomb_fixtures` from the inked reference portrait) run through the
 * browser's makeCells and colourMap give the same cells, estimate inputs and colour map.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { cellStats, colourMap, makeCells, type EngineNumbers, type Settings, type Spec } from '../../../web-shared/honeycomb/cells'
import { decodePrepared } from './loadPrepared'

const REPO = resolve(__dirname, '../../..')

interface Case {
  name: string
  settings: Settings
  spec: Spec
  count: number
  sums: { x: number; y: number; ri: number; solid: number }
  stats: { cells: number; lattice_mm2: number; frame_mm2: number; wall_mm: number }
  map: { h: number; w: number; black: number; subject: number; rows: number[] }
}

const fixture = JSON.parse(
  readFileSync(resolve(REPO, 'backend/apps/honeycomb/tests/fixtures/duo.json'), 'utf-8'),
) as { image: string; engine: EngineNumbers & { colour_ppm: number }; cases: Case[] }

const prepared = decodePrepared(readFileSync(resolve(REPO, fixture.image)))
const E = fixture.engine

describe('black & white parity with the server', () => {
  it('has fixtures, read with the ink', () => {
    expect(fixture.cases.length).toBeGreaterThanOrEqual(4)
    expect(prepared.I).toBeDefined()
  })

  for (const c of fixture.cases) {
    it(c.name, () => {
      const cells = makeCells(prepared, c.settings, E, c.spec)
      expect(cells.length).toBe(c.count)
      expect(cells.filter((cell) => cell.ri === 0).length).toBe(c.sums.solid)
      expect(cells.reduce((t, cell) => t + cell.x, 0)).toBeCloseTo(c.sums.x, 6)
      expect(cells.reduce((t, cell) => t + cell.y, 0)).toBeCloseTo(c.sums.y, 6)
      expect(cells.reduce((t, cell) => t + cell.ri, 0)).toBeCloseTo(c.sums.ri, 6)
      const stats = cellStats(cells, c.spec)
      expect(stats.cells).toBe(c.stats.cells)
      expect(Math.abs(stats.lattice_mm2 - c.stats.lattice_mm2)).toBeLessThanOrEqual(0.11)
      expect(Math.abs(stats.wall_mm - c.stats.wall_mm)).toBeLessThanOrEqual(0.11)
      const map = colourMap(prepared, c.settings, E, c.spec, E.colour_ppm)
      expect([map.h, map.w]).toEqual([c.map.h, c.map.w])
      expect(map.subject.reduce((t, v) => t + v, 0)).toBe(c.map.subject)
      expect(map.black.reduce((t, v) => t + v, 0)).toBe(c.map.black)
      const rows = Array.from({ length: map.h }, (_, j) =>
        map.black.subarray(j * map.w, (j + 1) * map.w).reduce((t, v) => t + v, 0))
      expect(rows).toEqual(c.map.rows)
    })
  }
})
