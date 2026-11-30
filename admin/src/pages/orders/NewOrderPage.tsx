import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Channel, Customer, OrderDetail, PaymentStatus, Product } from '../../api/types'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { CustomerPicker } from './CustomerPicker'
import { PAYMENT_LABELS } from './orderStatus'

const FIELDS = ['channel', 'channel_order_ref', 'customer', 'items', 'shipping_fee', 'payment_status']

interface Row {
  key: number
  product: string
  qty: string
  price: string
}

async function loadChoices(signal: AbortSignal) {
  const [channels, products] = await Promise.all([
    api.getAll<Channel>('/channels/', { signal }),
    api.getAll<Product>('/products/', { signal }),
  ])
  return { channels: channels.filter((c) => c.active), products: products.filter((p) => p.active) }
}

/** Field messages only come with a 400; a 409 (duplicate_order ...) carries values, so it goes to the banner. */
function asFieldError(error: unknown): unknown {
  return error instanceof ApiError && error.status === 400 ? error : null
}

/** The messages for one item row, from `items: [{qty: [...]}, {}]`. */
function rowErrors(error: unknown, index: number, name: string): string[] {
  if (!(error instanceof ApiError)) return []
  const items = error.fields.items
  if (!Array.isArray(items)) return []
  const row = items[index]
  if (!row || typeof row !== 'object') return []
  return fieldErrors(new ApiError(400, 'validation_error', '', row as Record<string, unknown>), name)
}

/** Messages about the item list as a whole (e.g. a product twice). */
function listErrors(error: unknown): string[] {
  if (!(error instanceof ApiError)) return []
  const items = error.fields.items
  if (!Array.isArray(items)) return fieldErrors(error, 'items')
  return items.filter((i): i is string => typeof i === 'string')
}

/** Enter an order by hand: a WhatsApp order, or a marketplace order typed in (docs/06 POST /orders/). */
export default function NewOrderPage() {
  const navigate = useNavigate()
  const choices = useApiData(loadChoices)
  const [channel, setChannel] = useState('')
  const [ref, setRef] = useState('')
  const [customer, setCustomer] = useState<Customer | null>(null)
  const [rows, setRows] = useState<Row[]>([{ key: 0, product: '', qty: '1', price: '' }])
  const [nextKey, setNextKey] = useState(1)
  const [shipping, setShipping] = useState('0')
  const [payment, setPayment] = useState<PaymentStatus>('pending')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const chosen = choices.data?.channels.find((c) => c.id === Number(channel))
  const needsRef = !!chosen && chosen.kind !== 'whatsapp'
  const fieldError = asFieldError(error)
  const banner =
    error instanceof ApiError && error.code === 'network_error'
      ? `${error.message} The order may have been saved: check the Orders list before saving it again.`
      : error instanceof ApiError && error.status !== 400
        ? error.message
        : formErrorMessage(fieldError ?? error, FIELDS)
  const filled = rows.every((r) => r.product && Number(r.qty) >= 1)
  const ready = !!chosen && !!customer && filled && (!needsRef || !!ref.trim())

  function update(key: number, change: Partial<Row>) {
    setRows(rows.map((r) => (r.key === key ? { ...r, ...change } : r)))
  }

  function addRow() {
    setRows([...rows, { key: nextKey, product: '', qty: '1', price: '' }])
    setNextKey(nextKey + 1)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (!ready || !chosen || !customer) return
    setBusy(true)
    setError(null)
    const body = {
      channel: chosen.id,
      channel_order_ref: ref.trim(),
      customer: customer.id,
      // a blank price takes the channel listing price, else the product base price
      items: rows.map((r) => ({ product: Number(r.product), qty: Number(r.qty), ...(r.price.trim() ? { unit_price: r.price.trim() } : {}) })),
      shipping_fee: shipping.trim() || '0',
      payment_status: payment,
    }
    try {
      const order = await api.post<OrderDetail>('/orders/', body)
      navigate(`/orders/${order.id}`)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (choices.loading && !choices.data) return <Loading label="Loading channels and products" />

  const products = choices.data?.products ?? []
  return (
    <section>
      <PageHeader title="New order">
        <Link to="/orders">Back to orders</Link>
      </PageHeader>
      <ErrorBanner message={choices.error ? formErrorMessage(choices.error) : null} onRetry={choices.reload} />
      <form className="panel" onSubmit={submit} noValidate aria-label="New order">
        <ErrorBanner message={banner} />
        <div className="form-grid">
          <Field label="Channel" errors={fieldErrors(fieldError, 'channel')}>
            <select value={channel} onChange={(e) => setChannel(e.target.value)}>
              <option value="">Choose a channel</option>
              {(choices.data?.channels ?? []).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.code}
                </option>
              ))}
            </select>
          </Field>
          {chosen && (
            <Field
              label={needsRef ? 'Marketplace order id' : 'Reference (optional)'}
              errors={fieldErrors(fieldError, 'channel_order_ref')}
              hint={needsRef ? undefined : 'Left blank, the order number is used.'}
            >
              <input value={ref} maxLength={120} onChange={(e) => setRef(e.target.value)} />
            </Field>
          )}
        </div>
        <CustomerPicker value={customer} channel={chosen?.id ?? null} onChange={setCustomer} errors={fieldErrors(fieldError, 'customer')} />
        <fieldset className="order-items">
          <legend>Items</legend>
          {rows.map((r, i) => (
            <div className="form-grid" key={r.key} role="group" aria-label={`Item ${i + 1}`}>
              <Field label="Product" errors={rowErrors(fieldError, i, 'product')}>
                <select value={r.product} onChange={(e) => update(r.key, { product: e.target.value })}>
                  <option value="">Choose a product</option>
                  {products.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.sku} · {p.name}
                      {p.tracking_level === 'unit' ? ' (made to order)' : ''}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Qty" errors={rowErrors(fieldError, i, 'qty')}>
                <input type="number" min={1} inputMode="numeric" value={r.qty} onChange={(e) => update(r.key, { qty: e.target.value })} />
              </Field>
              <Field label="Unit price (₹, before GST)" errors={rowErrors(fieldError, i, 'unit_price')} hint="Blank: the listing or base price.">
                <input inputMode="decimal" value={r.price} onChange={(e) => update(r.key, { price: e.target.value })} />
              </Field>
              {rows.length > 1 && (
                <button type="button" className="link-button" onClick={() => setRows(rows.filter((x) => x.key !== r.key))}>
                  Remove<span className="visually-hidden"> item {i + 1}</span>
                </button>
              )}
            </div>
          ))}
          {listErrors(fieldError).length > 0 && (
            <div className="field-error" aria-live="polite">
              {listErrors(fieldError).join(' ')}
            </div>
          )}
          <Button variant="secondary" onClick={addRow}>
            Add item
          </Button>
        </fieldset>
        <div className="form-grid">
          <Field label="Shipping fee (₹)" errors={fieldErrors(fieldError, 'shipping_fee')}>
            <input inputMode="decimal" value={shipping} onChange={(e) => setShipping(e.target.value)} />
          </Field>
          <Field label="Payment" errors={fieldErrors(fieldError, 'payment_status')}>
            <select value={payment} onChange={(e) => setPayment(e.target.value as PaymentStatus)}>
              {(Object.entries(PAYMENT_LABELS) as [PaymentStatus, string][]).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </Field>
        </div>
        <p className="muted">The order number is given by the server. Stock is reserved when the order is confirmed.</p>
        <div className="form-actions">
          <Button type="submit" busy={busy} disabled={!ready}>
            Save order
          </Button>
        </div>
      </form>
    </section>
  )
}
