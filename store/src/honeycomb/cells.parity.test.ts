/**
 * Parity with the server: the engine's fixtures (backend/apps/honeycomb/tests/fixtures/cells.json, written by
 * `manage.py export_honeycomb_fixtures` from the committed reference portrait) run through the browser's cells
 * give the same cells and the same estimate inputs (docs/honeycomb.md).
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { cellStats, makeCells, type EngineNumbers, type Settings, type Spec } from '../../../web-shared/honeycomb/cells'
import { decodePrepared } from './loadPrepared'

const REPO = resolve(__dirname, '../../..')

interface Case {
  name: string
  settings: Settings
  spec: Spec
  count: number
  first: [number, number, number, number][]
  subject: [number, number, number, number][]
  sums: { x: number; y: number; ri: number; solid: number }
  stats: { cells: number; lattice_mm2: number; frame_mm2: number; wall_mm: number }
}

const fixture = JSON.parse(
  readFileSync(resolve(REPO, 'backend/apps/honeycomb/tests/fixtures/cells.json'), 'utf-8'),
) as { image: string; engine: Omit<EngineNumbers, 'defaults' | 'limits' | 'lattice_t' | 'frame_t'>; cases: Case[] }

// the same decode path as the page (never a canvas: it would black out the background's tone)
const prepared = decodePrepared(readFileSync(resolve(REPO, fixture.image)))
const E = fixture.engine as EngineNumbers

describe('honeycomb cells parity with the server', () => {
  it('has fixtures', () => {
    expect(fixture.cases.length).toBeGreaterThanOrEqual(6)
  })

  for (const c of fixture.cases) {
    it(c.name, () => {
      const cells = makeCells(prepared, c.settings, E, c.spec)
      expect(cells.length).toBe(c.count)
      c.first.forEach(([x, y, ro, ri], i) => {
        expect(cells[i].x).toBeCloseTo(x, 9)
        expect(cells[i].y).toBeCloseTo(y, 9)
        expect(cells[i].ro).toBeCloseTo(ro, 9)
        expect(cells[i].ri).toBeCloseTo(ri, 9)
      })
      // face cells too: the tone rules (lum, gamma, dark exponent, the solid cut-off) decide their holes
      const firstFace = cells.length - c.subject.length
      c.subject.forEach(([x, y, ro, ri], i) => {
        const cell = cells[firstFace + i]
        expect(cell.x).toBeCloseTo(x, 9)
        expect(cell.y).toBeCloseTo(y, 9)
        expect(cell.ro).toBeCloseTo(ro, 9)
        expect(cell.ri).toBeCloseTo(ri, 9)
      })
      expect(cells.filter((cell) => cell.ri === 0).length).toBe(c.sums.solid)
      expect(cells.reduce((t, cell) => t + cell.x, 0)).toBeCloseTo(c.sums.x, 6)
      expect(cells.reduce((t, cell) => t + cell.y, 0)).toBeCloseTo(c.sums.y, 6)
      expect(cells.reduce((t, cell) => t + cell.ri, 0)).toBeCloseTo(c.sums.ri, 6)
      const stats = cellStats(cells, c.spec)
      expect(stats.cells).toBe(c.stats.cells)
      // rounded to 0.1 on both sides; a rounding tie may differ by one step
      expect(Math.abs(stats.lattice_mm2 - c.stats.lattice_mm2)).toBeLessThanOrEqual(0.11)
      expect(Math.abs(stats.frame_mm2 - c.stats.frame_mm2)).toBeLessThanOrEqual(0.11)
      expect(Math.abs(stats.wall_mm - c.stats.wall_mm)).toBeLessThanOrEqual(0.11)
    })
  }
})
