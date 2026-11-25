/** Shapes returned by the Ops core API. Decimals arrive as strings and are sent back as strings. */

export type PrinterStatus = 'free' | 'busy' | 'maintenance'

export interface Printer {
  id: number
  code: string
  name: string
  model: string
  serial_no: string
  status: PrinterStatus
  avg_watts: number
  active: boolean
  // Owner only (the API leaves these out for other roles)
  purchase_cost?: string
  resale_value?: string
  parts_budget?: string
  life_hours?: number
}

export interface Spool {
  id: number
  material: string
  colour: string
  brand: string
  grams_initial: string
  grams_left: string
  cost_per_kg: string
  opened_at: string | null
}

export interface LowSpool {
  spool: number
  material: string
  colour: string
  grams_left: string
}

/** GET /dashboard/: each section is present only for the roles that see it. */
export interface Dashboard {
  role: string
  low_spools?: LowSpool[]
}

export type BatchStatus = 'planned' | 'printing' | 'printed' | 'qc_done' | 'cancelled'

export interface Batch {
  id: number
  batch_no: string
  printer: number
  product: number
  qty_planned: number
  qty_good: number
  qty_rejected: number
  status: BatchStatus
  started_at: string | null
  ended_at: string | null
  /** unit codes of the lithophanes on this plate */
  lithophane_units: string[]
  // Owner only
  electricity_rate?: string | null
  filament_cost?: string
  electricity_cost?: string
  wear_rate?: string | null
  wear_cost?: string
}

export interface Product {
  id: number
  sku: string
  name: string
  category: string
  /** batch: printed in batches into stock; unit: made to order (lithophanes) */
  tracking_level: 'batch' | 'unit'
  base_price: string
  reorder_level: number
  active: boolean
}

export interface LithophaneUnit {
  id: number
  unit_code: string
  order: number
  order_no: string
  product: number
  status: string
  size: string
  approved_at: string | null
  batch: number | null
}

/** GET /batches/{id}/cost/ (Owner only) */
export interface BatchCost {
  filament_cost: string
  electricity_cost: string
  wear_cost: string
  batch_cost: string
  cost_per_good_unit: string | null
}

export interface Lot {
  id: number
  product: number
  batch: number
  on_hand: number
  reserved: number
  available: number
  location: string
  /** Owner only */
  unit_cost?: string
  created_at: string
}
