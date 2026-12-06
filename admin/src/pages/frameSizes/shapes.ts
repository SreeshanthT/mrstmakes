import type { FrameShape } from '../../api/types'

/** The frame shapes, as the API's `FrameSize.Shape` names them. */
export const SHAPES: { value: FrameShape; label: string }[] = [
  { value: 'rect', label: 'Rectangle' },
  { value: 'hexagon', label: 'Hexagon' },
  { value: 'circle', label: 'Circle / oval' },
]
