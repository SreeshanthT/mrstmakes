import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Batch, LithophaneUnit } from '../../api/types'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { loadLookups } from './lookups'

const FIELDS = ['printer', 'product', 'qty_planned', 'lithophane_units']

function UnitPicker({
  productId,
  selected,
  onChange,
  errors,
}: {
  productId: number
  selected: number[]
  onChange: (ids: number[]) => void
  errors: string[]
}) {
  const units = useApiData(
    (signal) => api.getAll<LithophaneUnit>('/lithophane/', { query: { plannable_for: productId }, signal }),
    [productId],
  )
  const toggle = (id: number) => onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id])

  return (
    <fieldset className={errors.length ? 'unit-picker field-invalid' : 'unit-picker'}>
      <legend>Lithophane units on this plate</legend>
      <ErrorBanner message={units.error ? formErrorMessage(units.error) : null} onRetry={units.reload} />
      {units.loading && !units.data ? (
        <Loading label="Loading approved units" />
      ) : units.data && units.data.length === 0 ? (
        <p className="muted">No approved units are waiting for this product.</p>
      ) : (
        <ul>
          {(units.data ?? []).map((u) => (
            <li key={u.id}>
              <label className="checkbox">
                <input type="checkbox" checked={selected.includes(u.id)} onChange={() => toggle(u.id)} />
                <strong>{u.unit_code}</strong> {u.order_no}
                {u.size && <span className="muted"> · {u.size}</span>}
                {u.status === 'rejected' && <span className="badge">reprint</span>}
              </label>
            </li>
          ))}
        </ul>
      )}
      {errors.length > 0 && (
        <div className="field-error" aria-live="polite">
          {errors.join(' ')}
        </div>
      )}
    </fieldset>
  )
}

export default function PlanBatchPage() {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const lookups = useApiData(loadLookups)
  const [printer, setPrinter] = useState('')
  const [product, setProduct] = useState(params.get('product') ?? '')
  const [qty, setQty] = useState('')
  const [units, setUnits] = useState<number[]>([])
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const printers = [...(lookups.data?.printers.values() ?? [])].filter((p) => p.active)
  const products = [...(lookups.data?.products.values() ?? [])].filter((p) => p.active)
  const chosen = lookups.data?.products.get(Number(product))
  const madeToOrder = chosen?.tracking_level === 'unit'

  function chooseProduct(value: string) {
    setProduct(value)
    setUnits([])
    setError(null)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const body = madeToOrder
      ? { printer: Number(printer) || null, product: Number(product) || null, lithophane_units: units }
      : { printer: Number(printer) || null, product: Number(product) || null, qty_planned: qty === '' ? null : Number(qty) }
    try {
      const batch = await api.post<Batch>('/batches/', body)
      navigate(`/batches/${batch.id}`)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (lookups.loading && !lookups.data) return <Loading label="Loading printers and products" />

  return (
    <section>
      <PageHeader title="Plan batch">
        <Link to="/batches">Back to batches</Link>
      </PageHeader>
      <ErrorBanner message={lookups.error ? formErrorMessage(lookups.error) : null} onRetry={lookups.reload} />
      <form className="panel" onSubmit={submit} noValidate aria-label="Plan batch">
        <ErrorBanner message={formErrorMessage(error, FIELDS)} />
        <div className="form-grid">
          <Field label="Printer" errors={fieldErrors(error, 'printer')}>
            <select value={printer} onChange={(e) => setPrinter(e.target.value)} required>
              <option value="">Choose a printer</option>
              {printers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.code} · {p.name} ({p.status})
                </option>
              ))}
            </select>
          </Field>
          <Field label="Product" errors={fieldErrors(error, 'product')}>
            <select value={product} onChange={(e) => chooseProduct(e.target.value)} required>
              <option value="">Choose a product</option>
              {products.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.sku} · {p.name}
                  {p.tracking_level === 'unit' ? ' (made to order)' : ''}
                </option>
              ))}
            </select>
          </Field>
          {chosen && !madeToOrder && (
            <Field label="Quantity on the plate" errors={fieldErrors(error, 'qty_planned')}>
              <input type="number" min={1} inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} />
            </Field>
          )}
        </div>
        {chosen && madeToOrder && (
          <UnitPicker
            productId={chosen.id}
            selected={units}
            onChange={setUnits}
            errors={fieldErrors(error, 'lithophane_units')}
          />
        )}
        <p className="muted">The batch number is given by the server when the batch is planned.</p>
        <div className="form-actions">
          <Button type="submit" busy={busy} disabled={!printer || !product || (madeToOrder && units.length === 0)}>
            {madeToOrder && units.length > 0 ? `Plan batch of ${units.length}` : 'Plan batch'}
          </Button>
        </div>
      </form>
    </section>
  )
}
