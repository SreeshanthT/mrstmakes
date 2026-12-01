import { render, screen } from '@testing-library/react'
import { MeshStandardMaterial, ShaderMaterial } from 'three'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { backlitPixels, renderPreviewPng, transmitted } from './backlit'
import { buildPanelGeometry, thin, type Grid } from './LithophaneMesh'
import { materialFor } from './materials'
import PreviewCanvas from './PreviewCanvas'

/** A 10 x 10 cell panel (11 x 11 vertices): 0.8 mm everywhere, 3 mm in one corner. */
function grid10(): Grid {
  const heightmap = new Float64Array(11 * 11).fill(0.8)
  heightmap[0] = 3
  return { heightmap, nx: 10, ny: 10 }
}

describe('panel mesh', () => {
  it('has front and back vertices, both surfaces and the walls, and the panel size', () => {
    const g = buildPanelGeometry(grid10(), 100, 150)
    expect(g.getAttribute('position').count).toBe(2 * 11 * 11 + 40 * 4) // front, back, and 4 per wall piece
    const triangles = (g.getIndex()?.count ?? 0) / 3
    expect(triangles).toBe(2 * (10 * 10 * 2) + 2 * 40) // front + back, and 40 outline edges x 2
    const box = g.boundingBox!
    expect([box.min.x, box.min.y, box.min.z]).toEqual([0, 0, 0])
    expect([box.max.x, box.max.y, box.max.z]).toEqual([100, 150, 3])
    // row 0 (the top of the picture) is at the top
    const pos = g.getAttribute('position')
    expect([pos.getX(0), pos.getY(0), pos.getZ(0)]).toEqual([0, 150, 3])
    expect(g.getAttribute('thickness').getX(0)).toBe(3)
  })

  it('thins a big grid for the screen but keeps its corners', () => {
    const big: Grid = { heightmap: new Float64Array(641 * 641).fill(1), nx: 640, ny: 640 }
    big.heightmap[640] = 2 // top-right corner
    const small = thin(big, 300)
    expect(small.nx + 1).toBeLessThanOrEqual(300)
    expect(small.heightmap[small.nx]).toBe(2)
    expect([small.xAt![0], small.xAt![small.nx]]).toEqual([0, 1]) // the true positions, ends included
    const odd = thin({ heightmap: new Float64Array(600 * 2), nx: 599, ny: 1 }, 300)
    expect(odd.nx + 1).toBeLessThanOrEqual(300) // the cap holds when the last column is extra
    // a thinned panel keeps its size, with the last (narrower) column where it really is
    const g = buildPanelGeometry(odd, 100, 10)
    expect(g.boundingBox!.max.x).toBeCloseTo(100)
    expect(thin(grid10(), 300)).toEqual(grid10()) // small enough already
  })
})

describe('light on', () => {
  it('switches to the backlit shader', () => {
    expect(materialFor('plain', 0.8)).toBeInstanceOf(MeshStandardMaterial)
    const lit = materialFor('lit', 0.8) as ShaderMaterial
    expect(lit).toBeInstanceOf(ShaderMaterial)
    expect(lit.uniforms.minThickness.value).toBe(0.8)
  })

  it('thin plastic lets the light through, thick plastic holds it back', () => {
    expect(transmitted(0.8, 0.8)).toBe(1)
    expect(transmitted(3, 0.8)).toBeLessThan(0.05)
    const px = backlitPixels(grid10(), 0.8)
    expect(px[0]).toBeLessThan(15) // the thick corner is dark
    expect(px[4]).toBe(255) // its neighbour is full light (red channel of warm white)
  })
})

describe('preview without WebGL', () => {
  afterEach(() => vi.restoreAllMocks())

  it('draws the backlit picture on a 2D canvas', () => {
    const putImageData = vi.fn()
    class FakeImageData {
      data: Uint8ClampedArray
      width: number
      height: number
      constructor(data: Uint8ClampedArray, width: number, height: number) {
        this.data = data
        this.width = width
        this.height = height
      }
    }
    vi.stubGlobal('ImageData', FakeImageData)
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(((type: string) =>
      type === '2d' ? ({ putImageData } as unknown as CanvasRenderingContext2D) : null) as never)
    render(<PreviewCanvas grid={grid10()} widthMm={100} heightMm={150} minMm={0.8} />)
    expect(screen.getByLabelText('Your lithophane, lit from behind')).toBeInTheDocument()
    expect(screen.getByText(/cannot show it in 3D/)).toBeInTheDocument()
    expect(putImageData).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('button', { name: /Light/ })).not.toBeInTheDocument()
  })
})

describe('the preview picture that is uploaded', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('is a PNG of the backlit panel, one pixel per point', async () => {
    const sizes: number[][] = []
    class FakeOffscreen {
      width: number
      height: number
      constructor(w: number, h: number) {
        this.width = w
        this.height = h
        sizes.push([w, h])
      }
      getContext() {
        return { putImageData: () => {} }
      }
      convertToBlob(opts: { type: string }) {
        return Promise.resolve(new Blob(['png'], { type: opts.type }))
      }
    }
    vi.stubGlobal('OffscreenCanvas', FakeOffscreen)
    vi.stubGlobal('ImageData', class {
      data: Uint8ClampedArray
      width: number
      height: number
      constructor(d: Uint8ClampedArray, w: number, h: number) {
        this.data = d
        this.width = w
        this.height = h
      }
    })
    const blob = await renderPreviewPng(grid10(), 0.8)
    expect(blob.type).toBe('image/png')
    expect(sizes[0]).toEqual([11, 11])
  })
})

