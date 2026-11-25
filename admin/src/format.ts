/** Display helpers. Amounts are rupees with two decimals; the API sends decimals as strings. */

const rupees = new Intl.NumberFormat('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const grams = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 })

export function formatMoney(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const n = Number(value)
  return Number.isFinite(n) ? `₹${rupees.format(n)}` : String(value)
}

export function formatGrams(value: string | number): string {
  const n = Number(value)
  return Number.isFinite(n) ? `${grams.format(n)} g` : String(value)
}

/** Printer wear per print hour: (purchase cost + parts budget - resale value) / life hours, as in the backend. */
export function wearRatePerHour(p: {
  purchase_cost?: string
  parts_budget?: string
  resale_value?: string
  life_hours?: number
}): number | null {
  if (p.purchase_cost === undefined || !p.life_hours) return null
  const spend = Number(p.purchase_cost) + Number(p.parts_budget ?? 0) - Number(p.resale_value ?? 0)
  return spend / p.life_hours
}
