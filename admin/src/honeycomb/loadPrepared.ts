import { decode } from 'fast-png'
import type { Prepared } from '../../../web-shared/honeycomb/cells'
import { fromPng } from '../../../web-shared/honeycomb/prepared'

/** The prepared image's PNG as the shared engine reads it (decoded here, never through a canvas: see fromPng). */
export function decodePrepared(bytes: Uint8Array | ArrayBuffer): Prepared {
  return fromPng(decode(bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes)))
}

/** Download a design's prepared image (a short signed link) and decode it. */
export async function loadPrepared(url: string, signal?: AbortSignal): Promise<Prepared> {
  let res: Response
  try {
    res = await fetch(url, { signal })
  } catch (err) {
    if (signal?.aborted) throw err
    throw new Error('The prepared artwork could not be loaded. Check the connection and try again.')
  }
  if (!res.ok) throw new Error('The prepared artwork could not be loaded. Please try again.')
  try {
    return decodePrepared(await res.arrayBuffer())
  } catch {
    throw new Error('The prepared artwork could not be read. Upload the art again.')
  }
}
