/**
 * The backlit look without WebGL: the light through each point is exp(-k·(t − t_min)), tinted warm like an LED
 * behind the panel. The 3D shader uses the same formula; this picture is also the `preview` upload and the
 * fallback for browsers without WebGL.
 */
import type { Grid } from './LithophaneMesh'

export const ABSORPTION_PER_MM = 1.6 // how fast PLA dims the light; 2.2 mm more plastic gives about 3 % of the light
export const WARM: [number, number, number] = [1.0, 0.86, 0.62] // a warm-white LED

export function transmitted(thickness: number, minMm: number) {
  return Math.exp(-ABSORPTION_PER_MM * Math.max(0, thickness - minMm))
}

/** RGBA pixels, one per vertex, row 0 at the top (as the picture). */
export function backlitPixels(grid: Grid, minMm: number): Uint8ClampedArray {
  const out = new Uint8ClampedArray(grid.heightmap.length * 4)
  for (let p = 0; p < grid.heightmap.length; p++) {
    const light = transmitted(grid.heightmap[p], minMm)
    out[p * 4] = 255 * WARM[0] * light
    out[p * 4 + 1] = 255 * WARM[1] * light
    out[p * 4 + 2] = 255 * WARM[2] * light
    out[p * 4 + 3] = 255
  }
  return out
}

/** Draw the backlit picture onto a 2D canvas, scaled to fit. */
export function drawBacklit(canvas: HTMLCanvasElement | OffscreenCanvas, grid: Grid, minMm: number) {
  const width = grid.nx + 1
  const height = grid.ny + 1
  const ctx = canvas.getContext('2d') as CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D | null
  if (!ctx) return false
  canvas.width = width
  canvas.height = height
  ctx.putImageData(new ImageData(backlitPixels(grid, minMm), width, height), 0, 0)
  return true
}

/** The backlit picture as a PNG: the `preview` that is uploaded with the quote. */
export async function renderPreviewPng(grid: Grid, minMm: number): Promise<Blob> {
  const canvas = new OffscreenCanvas(grid.nx + 1, grid.ny + 1)
  if (!drawBacklit(canvas, grid, minMm)) throw new Error('This browser cannot draw the preview.')
  return canvas.convertToBlob({ type: 'image/png' })
}
