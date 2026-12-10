import type { Prepared } from './cells'

/** A decoded PNG, as fast-png's `decode` gives it (each app decodes; this folder imports no npm package). */
export interface DecodedPng {
  width: number
  height: number
  channels: number
  depth: number
  data: ArrayLike<number>
}

/**
 * The prepared photo (grey tone, line-art ink and subject mask) as the cells read it. Read from the PNG's own
 * values, not through a canvas: a canvas premultiplies alpha, so every background pixel (mask 0) would come back
 * black, while the engine keeps its real tone, which the edge cells sample.
 */
export function fromPng(png: DecodedPng): Prepared {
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
