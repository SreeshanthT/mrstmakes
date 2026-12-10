/**
 * Line-art parity with the server (#310): the engine's line fixtures (backend/apps/honeycomb/tests/fixtures/
 * lines.json, written by `manage.py export_honeycomb_fixtures` from the reference portrait with its ink) run through
 * the browser's lineMask, lineStats and meshCells give the same strokes, stroke area and mesh (docs/honeycomb.md).
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { SMOOTH, cellStats, lineMask, lineStats, meshCells, smoothCount, type LineNumbers, type Settings, type Spec } from '../../../web-shared/honeycomb/cells'
import { decodePrepared } from './loadPrepared'

const REPO = resolve(__dirname, '../../..')

interface Case {
  name: string
  settings: Settings
  spec: Spec
  nx: number
  ny: number
  on: number
  rows: number[]
  cols: number[]
  black_mm2: number
  smooth_px: number
  mesh: { cells: number; lattice_mm2: number; frame_mm2: number; wall_mm: number }
}

const fixture = JSON.parse(
  readFileSync(resolve(REPO, 'backend/apps/honeycomb/tests/fixtures/lines.json'), 'utf-8'),
) as {
  image: string
  engine: LineNumbers & { bg_wall: number; smooth_kernel: number[]; smooth_pad: number; smooth_up: number }
  cases: Case[]
}

const prepared = decodePrepared(readFileSync(resolve(REPO, fixture.image)))

describe('line art parity with the server', () => {
  it('reads the ink from the prepared image', () => {
    expect(prepared.I).toBeDefined()
    expect(fixture.cases.length).toBeGreaterThanOrEqual(4)
  })

  it('smooths the strokes with the engine numbers', () => {
    const { smooth_kernel: kernel, smooth_pad: pad, smooth_up: up } = fixture.engine
    expect(SMOOTH).toEqual({ kernel, pad, up })
  })

  for (const c of fixture.cases) {
    it(c.name, () => {
      const mask = lineMask(prepared, c.settings, fixture.engine, c.spec)
      expect([mask.nx, mask.ny]).toEqual([c.nx, c.ny])
      const rows = Array.from({ length: mask.ny }, (_, j) => {
        let t = 0
        for (let i = 0; i < mask.nx; i++) t += mask.on[j * mask.nx + i]
        return t
      })
      const cols = Array.from({ length: mask.nx }, (_, i) => {
        let t = 0
        for (let j = 0; j < mask.ny; j++) t += mask.on[j * mask.nx + i]
        return t
      })
      expect(rows.reduce((a, b) => a + b, 0)).toBe(c.on)
      expect(rows).toEqual(c.rows)
      expect(cols).toEqual(c.cols)
      expect(lineStats(mask, c.spec).black_mm2).toBeCloseTo(c.black_mm2, 1)
      // the smooth outline: the same fine pixels as the engine's, but for float rounding right on the 0.5 level
      expect(Math.abs(smoothCount(mask) - c.smooth_px)).toBeLessThanOrEqual(Math.max(4, c.smooth_px * 1e-4))
      const mesh = cellStats(meshCells(c.spec, c.settings.mesh ?? 4.5, fixture.engine), c.spec)
      expect(mesh.cells).toBe(c.mesh.cells)
      expect(Math.abs(mesh.lattice_mm2 - c.mesh.lattice_mm2)).toBeLessThanOrEqual(0.11)
      expect(Math.abs(mesh.wall_mm - c.mesh.wall_mm)).toBeLessThanOrEqual(0.11)
    })
  }

  it('an image prepared before line art has no ink: no strokes', () => {
    const grey = { ...prepared, I: undefined }
    const c = fixture.cases[0]
    expect(lineMask(grey, c.settings, fixture.engine, c.spec).on.some((v) => v)).toBe(false)
  })
})
