import { preparedFromRGBA, type Prepared } from './cells'

/** Download the prepared photo (PNG: tone and subject mask) and read its pixels in the browser. */
export async function loadPrepared(url: string): Promise<Prepared> {
  const image = new Image()
  image.crossOrigin = 'anonymous' // the link may be on the storage host: the canvas must stay readable
  await new Promise<void>((resolve, reject) => {
    image.onload = () => resolve()
    image.onerror = () => reject(new Error('Your prepared photo could not be loaded. Please try again.'))
    image.src = url
  })
  const canvas = document.createElement('canvas')
  canvas.width = image.naturalWidth
  canvas.height = image.naturalHeight
  const ctx = canvas.getContext('2d', { willReadFrequently: true })
  if (!ctx) throw new Error('This browser cannot draw the preview.')
  ctx.drawImage(image, 0, 0)
  const pixels = ctx.getImageData(0, 0, canvas.width, canvas.height)
  return preparedFromRGBA(pixels.data, canvas.width, canvas.height)
}

/** The piece as the customer saw it, on a light wall, as a PNG (kept with the order). Null if it cannot be drawn. */
export function canvasPng(canvas: HTMLCanvasElement | null): Promise<Blob | null> {
  if (!canvas || typeof canvas.toBlob !== 'function') return Promise.resolve(null)
  return new Promise((resolve) => {
    try {
      canvas.toBlob((blob) => resolve(blob), 'image/png')
    } catch {
      resolve(null)
    }
  })
}
