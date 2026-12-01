import { describe, expect, it } from 'vitest'
import { build, cropToAspect, gridSize, grayFromRGBA, roundHalfUp, type Gray, type LithophaneParams } from './geometry'

const P: LithophaneParams = {
  widthMm: 100, heightMm: 150, minMm: 0.8, maxMm: 3.0, borderMm: 3.0, brightness: 0, contrast: 1,
}

function solid(value: number, width = 100, height = 150): Gray {
  return { width, height, data: new Uint8Array(width * height).fill(value) }
}

describe('lithophane geometry (docs/05)', () => {
  it('builds the vertex grid at 0.4 mm per pixel', () => {
    expect(gridSize(P)).toEqual([250, 375])
    const { heightmap, nx, ny } = build(solid(128), P)
    expect([nx, ny, heightmap.length]).toEqual([250, 375, 251 * 376])
  })

  it('white is thinnest inside, the border is full thickness', () => {
    const { heightmap, nx, ny, stats } = build(solid(255), { ...P, borderMm: 2 })
    const w = nx + 1
    expect(heightmap[0]).toBe(3.0) // corner, in the border
    expect(heightmap[(ny >> 1) * w + (nx >> 1)]).toBeCloseTo(0.8)
    expect(stats.max_thickness).toBe(3.0)
  })

  it('without a border, white and black give the analytic volumes', () => {
    const flat = { ...P, borderMm: 0 }
    expect(build(solid(255), flat).stats.volume_mm3).toBeCloseTo(100 * 150 * 0.8, 0)
    expect(build(solid(0), flat).stats.volume_mm3).toBeCloseTo(100 * 150 * 3.0, 0)
  })

  it('brightness and contrast change the volume', () => {
    const grey = solid(100)
    const base = build(grey, P).stats.volume_mm3
    expect(build(grey, { ...P, brightness: 0.2 }).stats.volume_mm3).toBeLessThan(base) // lighter is thinner
    expect(build(grey, { ...P, contrast: 2 }).stats.volume_mm3).toBeGreaterThan(base) // darker than mid gets darker
  })

  it('rounds ties up, like the server', () => {
    expect(roundHalfUp(252.5)).toBe(253)
    expect(gridSize({ ...P, widthMm: 101 })).toEqual([253, 375])
  })

  it('crops to the size aspect from the centre', () => {
    expect(cropToAspect(300, 100, 1)).toEqual({ x: 100, y: 0, width: 100, height: 100 })
    expect(cropToAspect(100, 300, 1)).toEqual({ x: 0, y: 100, width: 100, height: 100 })
  })

  it('takes transparent pixels as white and grey by the Pillow formula', () => {
    const rgba = new Uint8Array([0, 0, 0, 0, 255, 0, 0, 255])
    const g = grayFromRGBA(rgba, 2, 1)
    expect(Array.from(g.data)).toEqual([255, 76])
  })
})
