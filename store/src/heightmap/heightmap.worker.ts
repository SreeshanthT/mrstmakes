/// <reference lib="webworker" />
/**
 * Builds the lithophane off the main thread, so a 12 MP photo never freezes the page. The cropped photo is
 * drawn once at most EXPORT_LONG_SIDE on its long side (the JPEG that is uploaded, so the preview and the
 * server's slice start from the same pixels); brightness and contrast only redo the last, cheap step.
 */
import { gridLuma, grayFromRGBA, heightmapFromGrid, stats, type Gray, type LithophaneParams } from './geometry'
import { EXPORT_LONG_SIDE, type CropBox, type WorkerRequest, type WorkerResponse } from './protocol'

let photo: Gray | null = null
let grid: { key: string; luma: Gray } | null = null

function draw(bitmap: ImageBitmap, crop: CropBox) {
  const scale = Math.min(1, EXPORT_LONG_SIDE / Math.max(crop.width, crop.height))
  const width = Math.max(1, Math.round(crop.width * scale))
  const height = Math.max(1, Math.round(crop.height * scale))
  const canvas = new OffscreenCanvas(width, height)
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('This browser cannot prepare the photo.')
  ctx.fillStyle = '#ffffff' // transparent areas are white (docs/05)
  ctx.fillRect(0, 0, width, height)
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(bitmap, crop.x, crop.y, crop.width, crop.height, 0, 0, width, height)
  bitmap.close()
  const pixels = ctx.getImageData(0, 0, width, height)
  return { canvas, gray: grayFromRGBA(pixels.data, width, height) }
}

function build(id: number, params: LithophaneParams, exported?: Blob): WorkerResponse {
  if (!photo) throw new Error('No photo yet.')
  // the grid depends on the size only; brightness and contrast come after it
  const key = [params.widthMm, params.heightMm].join('x')
  if (!grid || grid.key !== key) grid = { key, luma: gridLuma(photo, params) }
  const heightmap = heightmapFromGrid(grid.luma, params)
  const nx = grid.luma.width - 1
  const ny = grid.luma.height - 1
  return { id, type: 'built', heightmap, nx, ny, stats: stats(heightmap, nx, ny, params), photo: exported }
}

self.onmessage = async (event: MessageEvent<WorkerRequest>) => {
  const msg = event.data
  try {
    let answer: WorkerResponse
    if (msg.type === 'load') {
      const { canvas, gray } = draw(msg.bitmap, msg.crop)
      photo = gray
      grid = null
      const blob = await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.9 })
      answer = build(msg.id, msg.params, blob)
    } else {
      answer = build(msg.id, msg.params)
    }
    const transfer: Transferable[] = answer.type === 'built' ? [answer.heightmap.buffer] : []
    ;(self as DedicatedWorkerGlobalScope).postMessage(answer, transfer)
  } catch (err) {
    const message = err instanceof Error ? err.message : 'The photo could not be prepared.'
    ;(self as DedicatedWorkerGlobalScope).postMessage({ id: msg.id, type: 'error', message } satisfies WorkerResponse)
  }
}
