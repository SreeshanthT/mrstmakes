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
