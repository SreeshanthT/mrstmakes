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

const dateTime = new Intl.DateTimeFormat('en-IN', { dateStyle: 'medium', timeStyle: 'short' })

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? value : dateTime.format(d)
}

/** A Date as the value of an <input type="datetime-local"> in the browser's time zone. */
export function toLocalInput(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`
}

/** Time between two moments as "2 h 10 min" (or "35 min"); "—" without a valid start. */
export function formatDuration(from: string | null | undefined, to: Date = new Date()): string {
  const start = from ? new Date(from).getTime() : Number.NaN
  if (Number.isNaN(start)) return '—'
  const minutes = Math.max(0, Math.floor((to.getTime() - start) / 60000))
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return h ? `${h} h ${m} min` : `${m} min`
}

/** 61 -> "1 h 1 min", 5 -> "5 min"; null when unknown. */
export function minutesLabel(min: number | null | undefined): string | null {
  if (min === null || min === undefined) return null
  const h = Math.floor(min / 60)
  const m = min % 60
  return h ? `${h} h ${m} min` : `${m} min`
}
