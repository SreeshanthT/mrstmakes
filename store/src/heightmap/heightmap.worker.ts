/// <reference lib="webworker" />
/**
 * Builds the lithophane off the main thread, so a 12 MP photo never freezes the page. The cropped photo is
 * drawn once at most EXPORT_LONG_SIDE on its long side and encoded as the JPEG that is uploaded; the model is
 * built from that JPEG decoded again, so the preview and the server's slice start from exactly the same
 * pixels. Brightness and contrast only redo the last, cheap step. Every answer carries the current JPEG and
 * crop, so the page never pairs a model with another photo.
 */
import { gridLuma, grayFromRGBA, heightmapFromGrid, stats, type Gray, type LithophaneParams } from './geometry'
import { EXPORT_LONG_SIDE, type CropBox, type WorkerRequest, type WorkerResponse } from './protocol'

let photo: { gray: Gray; jpeg: Blob; crop: CropBox } | null = null
let grid: { key: string; luma: Gray } | null = null

function canvas2d(width: number, height: number) {
  const canvas = new OffscreenCanvas(width, height)
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('This browser cannot prepare the photo.')
  return { canvas, ctx }
}

async function prepare(bitmap: ImageBitmap, crop: CropBox) {
  const scale = Math.min(1, EXPORT_LONG_SIDE / Math.max(crop.width, crop.height))
  const width = Math.max(1, Math.round(crop.width * scale))
  const height = Math.max(1, Math.round(crop.height * scale))
  const { canvas, ctx } = canvas2d(width, height)
  ctx.fillStyle = '#ffffff' // transparent areas are white (docs/05)
  ctx.fillRect(0, 0, width, height)
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(bitmap, crop.x, crop.y, crop.width, crop.height, 0, 0, width, height)
  bitmap.close()
  const jpeg = await canvas.convertToBlob({ type: 'image/jpeg', quality: 0.9 })
  // the server builds from this JPEG: decode it and build from the same pixels
  const decoded = await createImageBitmap(jpeg)
  const again = canvas2d(decoded.width, decoded.height)
  again.ctx.drawImage(decoded, 0, 0)
  decoded.close()
  const pixels = again.ctx.getImageData(0, 0, again.canvas.width, again.canvas.height)
  return { gray: grayFromRGBA(pixels.data, pixels.width, pixels.height), jpeg, crop }
}

function build(id: number, params: LithophaneParams, sizeId: number): WorkerResponse {
  if (!photo) throw new Error('No photo yet.')
  // the grid depends on the photo and the size only; brightness and contrast come after it
  const key = [params.widthMm, params.heightMm].join('x')
  if (!grid || grid.key !== key) grid = { key, luma: gridLuma(photo.gray, params) }
  const heightmap = heightmapFromGrid(grid.luma, params)
  const nx = grid.luma.width - 1
  const ny = grid.luma.height - 1
  return {
    id, type: 'built', heightmap, nx, ny, stats: stats(heightmap, nx, ny, params), photo: photo.jpeg, crop: photo.crop,
    params, sizeId,
  }
}

self.onmessage = async (event: MessageEvent<WorkerRequest>) => {
  const msg = event.data
  try {
    if (msg.type === 'load') {
      photo = await prepare(msg.bitmap, msg.crop)
      grid = null
    }
    const answer = build(msg.id, msg.params, msg.sizeId)
    const transfer: Transferable[] = answer.type === 'built' ? [answer.heightmap.buffer] : []
    ;(self as DedicatedWorkerGlobalScope).postMessage(answer, transfer)
  } catch (err) {
    const message = err instanceof Error ? err.message : 'The photo could not be prepared.'
    ;(self as DedicatedWorkerGlobalScope).postMessage({ id: msg.id, type: 'error', message } satisfies WorkerResponse)
  }
}
