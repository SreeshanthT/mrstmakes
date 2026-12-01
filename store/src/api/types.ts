/** A flat lithophane size the store offers (GET /store/lithophane/options/). Decimals come as strings. */
export interface SizeOption {
  id: number
  name: string
  width_mm: string
  height_mm: string
  orientation: 'portrait' | 'landscape' | 'square'
  min_thickness_mm: string
  max_thickness_mm: string
  border_mm: string
  addon_name: string
  addon_price: string
  /** the lowest price for this size; null while the shop cannot quote */
  from_price: string | null
}

/** POST /store/lithophane/estimate/ */
export interface Estimate {
  price: string
  eta_days: number
  currency: string
}

export interface LithophaneOptions {
  sizes: SizeOption[]
  turnaround_days: number
  currency: string
}
