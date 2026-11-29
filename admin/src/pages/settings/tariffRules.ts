import type { TariffSlot } from '../../api/types'

const DAY = 24 * 60
export const KSEB: TariffSlot[] = [
  { start: '06:00', end: '18:00', rate_per_kwh: '' },
  { start: '18:00', end: '22:00', rate_per_kwh: '' },
  { start: '22:00', end: '06:00', rate_per_kwh: '' },
]

function minutes(t: string): number | null {
  const m = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(t.trim())
  return m ? Number(m[1]) * 60 + Number(m[2]) : null
}

const hhmm = (m: number) => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`

/** The API's rule (core/tariff.py): the slots cover all 24 hours once; a slot may cross midnight; one slot
 * with start = end is the whole day. Returns what is wrong, or null. */
export function slotProblem(slots: TariffSlot[]): string | null {
  if (!slots.length) return 'Add at least one slot.'
  const pieces: [number, number][] = []
  for (const slot of slots) {
    const s = minutes(slot.start)
    const e = minutes(slot.end)
    if (s === null || e === null) return 'Times are HH:MM, for example 06:00.'
    const rate = slot.rate_per_kwh.trim()
    // as the API's parse_rate: a number from 0 to 100000 with at most 2 decimals
    if (!/^(\d+(\.\d{0,2})?|\.\d{1,2})$/.test(rate) || Number(rate) > 100000) {
      return 'Each rate is a number from 0 to 100000 with up to 2 decimals.'
    }
    if (s === e) {
      if (slots.length !== 1) return `The slot ${slot.start} to ${slot.end} has no length.`
      return null
    }
    if (e > s) pieces.push([s, e])
    else if (e === 0) pieces.push([s, DAY]) // ends at midnight
    else pieces.push([s, DAY], [0, e])
  }
  pieces.sort((a, b) => a[0] - b[0])
  let at = 0
  for (const [s, e] of pieces) {
    if (s > at) return `No rate from ${hhmm(at)} to ${hhmm(s)}.`
    if (s < at) return `Slots overlap at ${hhmm(s)}.`
    at = e
  }
  return at === DAY ? null : `No rate from ${hhmm(at)} to 24:00.`
}

/** Tomorrow in IST, as the API counts it (a new tariff starts tomorrow or later). */
export function tomorrowIst(now = new Date()): string {
  const today = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Kolkata' }).format(now) // YYYY-MM-DD
  const d = new Date(`${today}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + 1)
  return d.toISOString().slice(0, 10)
}
