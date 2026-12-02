import type { CropBox } from './protocol'

/**
 * The centre of a picture with the size's shape (width / height), exactly as the server crops artwork
 * (backend/apps/production/lithophane_geometry.py `_crop_to_aspect`): the side is rounded half up, the offset down.
 */
export function centreCrop(width: number, height: number, aspect: number): CropBox {
  if (width / height > aspect) {
    const w = Math.max(1, Math.floor(height * aspect + 0.5))
    return { x: Math.floor((width - w) / 2), y: 0, width: w, height }
  }
  const h = Math.max(1, Math.floor(width / aspect + 0.5))
  return { x: 0, y: Math.floor((height - h) / 2), width, height: h }
}
