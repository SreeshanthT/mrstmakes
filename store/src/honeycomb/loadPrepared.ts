import { decode } from 'fast-png'
import type { Prepared } from '../../../web-shared/honeycomb/cells'
import { fromPng } from '../../../web-shared/honeycomb/prepared'

/**
 * The prepared photo's PNG as the cells read it: decoded here (fast-png), read by the shared engine's `fromPng`.
 * The parity test goes through this same function.
 */
export function decodePrepared(bytes: Uint8Array | ArrayBuffer): Prepared {
  return fromPng(decode(bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)))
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
