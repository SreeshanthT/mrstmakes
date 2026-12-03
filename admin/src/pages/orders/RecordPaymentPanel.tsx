import { useRef, useState, type FormEvent } from 'react'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import { newIdempotencyKey } from '../../api/idempotency'
import type { OrderDetail } from '../../api/types'
import { formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { METHOD_LABELS } from './orderStatus'

/** Today as YYYY-MM-DD in the browser's time zone (the date input's format). */
function today(): string {
  const now = new Date()
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

/**
 * A payment collected outside the app (WhatsApp or Instagram, then UPI, bank or cash). Recording it marks the
 * order paid and, for a new order, confirms it exactly as an online payment would (docs/06).
 */
export default function RecordPaymentPanel({ order, onDone }: { order: OrderDetail; onDone: (o: OrderDetail) => void }) {
  const key = useRef<string | null>(null)
  const [method, setMethod] = useState('upi')
  const [reference, setReference] = useState('')
  const [date, setDate] = useState(today())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [local, setLocal] = useState<Record<string, string>>({})

  async function submit(event: FormEvent) {
    event.preventDefault()
    const found: Record<string, string> = {}
    if (method !== 'cash' && !reference.trim()) found.reference = 'Enter the UPI or bank reference.'
    if (!date) found.paid_at = 'Enter the date it was paid.'
    else if (date > today()) found.paid_at = 'The payment date cannot be in the future.'
    setLocal(found)
    if (Object.keys(found).length) return
    key.current ??= newIdempotencyKey()
    setBusy(true)
    setError(null)
    try {
      // today: "now" on the server; an earlier day: noon that day, India time
      const body: Record<string, string> = { method, reference: reference.trim() }
      if (date !== today()) body.paid_at = `${date}T12:00:00+05:30`
      const next = await api.post<OrderDetail>(`/orders/${order.id}/record-payment/`, body, {
        headers: { 'Idempotency-Key': key.current },
      })
      key.current = null
      onDone(next)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  const errorsFor = (name: string) => [
    ...(local[name] ? [local[name]] : []),
    ...(error instanceof ApiError ? fieldErrors(error, name) : []),
  ]

  return (
    <section className="panel" aria-label="Record payment">
      <h2>Record payment</h2>
      <p className="muted">
        Collected {formatMoney(order.total)} on WhatsApp, Instagram or in person? Record it here.
        {order.status === 'new' && ' The order is then confirmed, as after an online payment.'}
      </p>
      <form onSubmit={submit} noValidate aria-label="Record payment">
        <ErrorBanner message={error ? formErrorMessage(error, ['method', 'reference', 'paid_at']) : null} />
        <fieldset disabled={busy}>
          <Field label="Paid by" errors={errorsFor('method')}>
            <select name="method" value={method} onChange={(e) => setMethod(e.target.value)}>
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
            <input name="reference" maxLength={60} value={reference} onChange={(e) => setReference(e.target.value)} />
          </Field>
          <Field label="Date paid" errors={errorsFor('paid_at')}>
            <input name="paid_at" type="date" max={today()} value={date} onChange={(e) => setDate(e.target.value)} />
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
