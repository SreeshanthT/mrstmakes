import type { SizeOption } from '../api/types'
import type { LithophaneParams } from './geometry'

/** A size from the API (decimals as strings) with the customer's brightness and contrast. */
export function paramsFor(size: SizeOption, brightness: number, contrast: number): LithophaneParams {
  return {
    widthMm: Number(size.width_mm),
    heightMm: Number(size.height_mm),
    minMm: Number(size.min_thickness_mm),
    maxMm: Number(size.max_thickness_mm),
    borderMm: Number(size.border_mm),
    brightness,
    contrast,
  }
}
