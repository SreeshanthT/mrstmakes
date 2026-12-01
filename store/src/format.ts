/** "1249.00" -> "₹1,249" (Indian grouping); paise only when there are any. The store sells in INR only
 * (docs/06: the options answer `currency: "INR"`). */
export function formatPrice(value: string | number): string {
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  const whole = Number.isInteger(n)
  return n.toLocaleString('en-IN', {
    style: 'currency',
    currency: 'INR',
    minimumFractionDigits: whole ? 0 : 2,
    maximumFractionDigits: whole ? 0 : 2,
  })
}

/** "150.0" (mm) -> "15" (cm) */
export const cm = (mm: string) => String(Number(mm) / 10)
