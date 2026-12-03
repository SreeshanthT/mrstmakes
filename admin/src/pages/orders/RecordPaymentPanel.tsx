import { useId, useRef, useState, type FormEvent } from 'react'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import { newIdempotencyKey } from '../../api/idempotency'
import type { OrderDetail } from '../../api/types'
import { formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { METHOD_LABELS } from './orderStatus'

/** The longest reference the server keeps whole ("manual:" + reference in 64 characters). */
const MAX_REFERENCE = 57
/** Answers that mean the order moved on meanwhile (paid, cancelled, opened online, or recorded by a lost
 * earlier attempt): reload it instead of asking again. */
const STALE = new Set(['not_pending', 'order_cancelled', 'paid_online', 'idempotency_key_reused'])
const PAID_BEFORE_PLACED_DAYS = 30

/** A date as YYYY-MM-DD in the browser's time zone (the date input's format). */
function ymd(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}
const today = () => ymd(new Date())

/**
 * A payment collected outside the app (WhatsApp or Instagram, then UPI, bank or cash). Recording it marks the
 * order paid and, for a new order, confirms it exactly as an online payment would (docs/06).
 */
export default function RecordPaymentPanel({
  order,
  onDone,
  onStale,
}: {
  order: OrderDetail
  onDone: (o: OrderDetail) => void
  onStale: () => void
}) {
  const heading = useId()
  const key = useRef<string | null>(null)
  const [method, setMethod] = useState('upi')
  const [reference, setReference] = useState('')
  // null: "today", whenever the form is sent (a page left open past midnight still means today)
  const [date, setDate] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [local, setLocal] = useState<Record<string, string>>({})

  // a changed form is a new request: a new Idempotency-Key, so a lost earlier answer cannot block it
  const edit = <T,>(set: (v: T) => void) => (v: T) => {
    key.current = null
    set(v)
  }
  const earliest = ymd(new Date(new Date(order.placed_at).getTime() - PAID_BEFORE_PLACED_DAYS * 86_400_000))

  async function submit(event: FormEvent) {
    event.preventDefault()
    const day = date ?? today()
    const found: Record<string, string> = {}
    if (method !== 'cash' && !reference.trim()) found.reference = 'Enter the UPI or bank reference.'
    if (!day) found.paid_at = 'Enter the date it was paid.'
    else if (day > today()) found.paid_at = 'The payment date cannot be in the future.'
    else if (day < earliest) found.paid_at = 'The payment date is long before the order was placed; check the year.'
    setLocal(found)
    if (Object.keys(found).length) return
    key.current ??= newIdempotencyKey()
    setBusy(true)
    setError(null)
    try {
      const body: Record<string, string> = { method, reference: reference.trim() }
      if (day !== today()) {
        // an earlier day: noon that day, India time, but never before the order was placed
        const noon = `${day}T12:00:00+05:30`
        body.paid_at = new Date(noon) < new Date(order.placed_at) ? order.placed_at : noon
      } // today: "now" on the server
      const next = await api.post<OrderDetail>(`/orders/${order.id}/record-payment/`, body, {
        headers: { 'Idempotency-Key': key.current },
      })
      key.current = null
      onDone(next)
    } catch (err) {
      setError(err)
      if (err instanceof ApiError && STALE.has(err.code)) {
        key.current = null
        onStale()
      }
    } finally {
      setBusy(false)
    }
  }

  const errorsFor = (name: string) => [
    ...(local[name] ? [local[name]] : []),
    ...(error instanceof ApiError ? fieldErrors(error, name) : []),
  ]

  return (
    <section className="panel" aria-labelledby={heading}>
      <h2 id={heading}>Record payment</h2>
      <p className="muted">
        Collected {formatMoney(order.total)} on WhatsApp, Instagram or in person? Record it here.
        {order.status === 'new' && ' The order is then confirmed, as after an online payment.'}
      </p>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={error ? formErrorMessage(error, ['method', 'reference', 'paid_at']) : null} />
        <fieldset disabled={busy}>
          <Field label="Paid by" errors={errorsFor('method')}>
            <select name="method" value={method} onChange={(e) => edit(setMethod)(e.target.value)}>
              {['upi', 'bank', 'cash', 'other'].map((m) => (
                <option key={m} value={m}>
                  {METHOD_LABELS[m]}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label={method === 'cash' ? 'Reference (optional)' : 'Reference'}
            errors={errorsFor('reference')}
            hint="The UPI transaction id or bank reference, so the payment can be found later."
          >
            <input
              name="reference"
              maxLength={MAX_REFERENCE}
              value={reference}
              onChange={(e) => edit(setReference)(e.target.value)}
            />
          </Field>
          <Field label="Date paid" errors={errorsFor('paid_at')}>
            <input
              name="paid_at"
              type="date"
              min={earliest}
              max={today()}
              value={date ?? today()}
              onChange={(e) => edit(setDate)(e.target.value)}
            />
          </Field>
        </fieldset>
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            Record {formatMoney(order.total)} paid
          </Button>
        </div>
      </form>
    </section>
  )
}
