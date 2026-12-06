import type { FrameShape, FrameStyle } from '../../api/types'

/** The honeycomb products (#327), as the API's `FrameSize.Style` names them. */
export const STYLES: { value: FrameStyle; label: string }[] = [
  { value: 'honeycomb', label: 'Honeycomb (desk stand)' },
  { value: 'duo', label: 'Black & white' },
  { value: 'line', label: 'Line art' },
]

/** The frame shapes, as the API's `FrameSize.Shape` names them. */
export const SHAPES: { value: FrameShape; label: string }[] = [
  { value: 'rect', label: 'Rectangle' },
  { value: 'hexagon', label: 'Hexagon' },
  { value: 'circle', label: 'Circle / oval' },
]
