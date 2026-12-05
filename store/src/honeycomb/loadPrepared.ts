import { decode } from 'fast-png'
import type { Prepared } from './cells'

/**
 * The prepared photo's PNG (grey tone, line-art ink and subject mask) as the cells read it. Decoded here, not through a canvas:
 * a canvas premultiplies alpha, so every background pixel (mask 0) would come back black, while the engine keeps
 * its real tone, which the edge cells sample. The parity test goes through this same function.
 */
export function decodePrepared(bytes: Uint8Array | ArrayBuffer): Prepared {
  const png = decode(bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes))
  const { width: w, height: h, channels } = png
  const data = png.data
  const max = png.depth === 16 ? 65535 : 255
  const n = w * h
  const L = new Float32Array(n)
  const A = new Uint8Array(n)
  const hasAlpha = channels === 2 || channels === 4
  // RGBA (#308): green is the line-art ink; an older grey and mask image has none (no line art then)
  const I = channels === 4 ? new Uint8Array(n) : undefined
  for (let i = 0; i < n; i++) {
    const at = i * channels
    // grey (1-2 channels) or red as the tone (3-4 channels), as PIL's LA / RGBA keep it
    L[i] = Number(data[at]) / max
    A[i] = hasAlpha ? (Number(data[at + channels - 1]) > max / 2 ? 1 : 0) : 1
    if (I) I[i] = max === 255 ? Number(data[at + 1]) : Math.round((Number(data[at + 1]) / max) * 255)
  }
  return I ? { w, h, L, A, I } : { w, h, L, A }
}

/** Download the prepared photo (a short signed link) and decode it. */
export async function loadPrepared(url: string): Promise<Prepared> {
  let res: Response
  try {
    res = await fetch(url)
  } catch {
    throw new Error('Your prepared photo could not be loaded. Check your connection and try again.')
  }
  if (!res.ok) throw new Error('Your prepared photo could not be loaded. Please try again.')
  try {
    return decodePrepared(await res.arrayBuffer())
  } catch {
    throw new Error('Your prepared photo could not be read. Please try again.')
  }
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
