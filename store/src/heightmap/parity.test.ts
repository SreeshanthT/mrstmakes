/**
 * Parity with the server: the shared fixtures (backend/apps/production/tests/fixtures/lithophane) run
 * through the browser geometry give the volumes the Python reference wrote in expected.json (docs/05).
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { PNG } from 'pngjs'
import { describe, expect, it } from 'vitest'
import { build, grayFromRGBA, type LithophaneParams } from './geometry'

const FIXTURES = resolve(__dirname, '../../../backend/apps/production/tests/fixtures/lithophane')

interface Case {
  image: string
  params: { width_mm: number; height_mm: number; min_mm?: number; max_mm?: number; border_mm?: number; brightness?: number; contrast?: number }
  mm_per_px: number
  expected: { volume_mm3: number; max_thickness: number; detail_mm: number }
}

const spec = JSON.parse(readFileSync(resolve(FIXTURES, 'expected.json'), 'utf-8')) as { cases: Case[] }

function params(c: Case): LithophaneParams {
  return {
    widthMm: c.params.width_mm,
    heightMm: c.params.height_mm,
    minMm: c.params.min_mm ?? 0.8,
    maxMm: c.params.max_mm ?? 3.0,
    borderMm: c.params.border_mm ?? 3.0,
    brightness: c.params.brightness ?? 0,
    contrast: c.params.contrast ?? 1,
  }
}

describe('geometry parity with the server', () => {
  it('has fixtures', () => {
    expect(spec.cases.length).toBeGreaterThanOrEqual(4)
  })

  for (const c of spec.cases) {
    it(`${c.image} ${c.params.width_mm}x${c.params.height_mm}`, () => {
      const png = PNG.sync.read(readFileSync(resolve(FIXTURES, c.image)))
      const gray = grayFromRGBA(png.data, png.width, png.height)
      const { stats } = build(gray, params(c), c.mm_per_px)
      const want = c.expected
      expect(Math.abs(stats.volume_mm3 - want.volume_mm3) / want.volume_mm3).toBeLessThan(0.01)
      expect(Math.abs(stats.detail_mm - want.detail_mm) / want.detail_mm).toBeLessThan(0.02)
      expect(stats.max_thickness).toBe(want.max_thickness)
    })
  }
})
