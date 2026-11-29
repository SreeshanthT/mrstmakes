import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { ApiError, api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Batch, LithophaneUnit } from '../../api/types'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { loadLookups } from './lookups'

const FIELDS = ['printer', 'product', 'qty_planned', 'lithophane_units']

/**
 * Messages for the unit picker. A validation error carries messages; a service error about the units
 * (unit_not_found, unit_in_other_batch ...) carries ids or codes, so its own message is shown instead.
 */
function unitErrors(error: unknown): string[] {
  if (!(error instanceof ApiError)) return []
  if (error.code === 'validation_error') return fieldErrors(error, 'lithophane_units')
  return 'lithophane_units' in error.fields || 'unit' in error.fields ? [error.message] : []
}

/** Service errors about units are shown by the picker, not the banner. */
function bannerMessage(error: unknown): string | null {
  if (unitErrors(error).length && error instanceof ApiError && error.code !== 'validation_error') return null
  return formErrorMessage(error, FIELDS)
}

function UnitPicker({
  productId,
  version,
  selected,
  onChange,
  errors,
}: {
  productId: number
  /** bumped after a refused plan, so the list is fetched again */
  version: number
  selected: number[]
  onChange: (ids: number[]) => void
  errors: string[]
}) {
  const units = useApiData(
    (signal) => api.getAll<LithophaneUnit>('/lithophane/', { query: { plannable_for: productId }, signal }),
    [productId, version],
  )
  // drop ticks for units that are no longer on the list (planned by someone else meanwhile)
  useEffect(() => {
    if (!units.data) return
    const listed = new Set(units.data.map((u) => u.id))
    if (selected.some((id) => !listed.has(id))) onChange(selected.filter((id) => listed.has(id)))
  }, [units.data, selected, onChange])
  const toggle = (id: number) => onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id])

  return (
    <fieldset className={errors.length ? 'unit-picker field-invalid' : 'unit-picker'}>
      <legend>Lithophane units on this plate</legend>
      <ErrorBanner message={units.error ? formErrorMessage(units.error) : null} onRetry={units.reload} />
      {units.loading ? (
        <Loading label="Loading approved units" />
      ) : units.error ? null : units.data && units.data.length === 0 ? (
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
  const [pickerVersion, setPickerVersion] = useState(0)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const printers = [...(lookups.data?.printers.values() ?? [])].filter((p) => p.active)
  const products = [...(lookups.data?.products.values() ?? [])].filter((p) => p.active)
  // only an active product can be planned; a ?product= link to anything else is ignored
  const chosen = products.find((p) => p.id === Number(product))
  const madeToOrder = chosen?.tracking_level === 'unit'
  const qtyMissing = !!chosen && !madeToOrder && qty === ''

  function chooseProduct(value: string) {
    setProduct(value)
    setUnits([])
    setError(null)
  }

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    // without a printer the batch is printed in runs on the printers assigned to it (P1.8)
    const onPrinter = printer ? { printer: Number(printer) } : {}
    const body = madeToOrder
      ? { ...onPrinter, product: chosen.id, lithophane_units: units }
      : { ...onPrinter, product: chosen?.id, qty_planned: Number(qty) }
    try {
      const batch = await api.post<Batch>('/batches/', body)
      navigate(`/batches/${batch.id}`)
    } catch (err) {
      setError(err)
      setBusy(false)
      if (madeToOrder && unitErrors(err).length) setPickerVersion((v) => v + 1) // the units may have changed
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
        <ErrorBanner message={bannerMessage(error)} />
        <div className="form-grid">
          <Field
            label="Printer"
            errors={fieldErrors(error, 'printer')}
            hint="Leave it to assign printers after planning: each print on them is recorded as a run of the batch."
          >
            <select value={printer} onChange={(e) => setPrinter(e.target.value)}>
              <option value="">No printer: assign printers after planning</option>
              {printers.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.code} · {p.name} ({p.status})
                </option>
              ))}
            </select>
          </Field>
          <Field label="Product" errors={fieldErrors(error, 'product')}>
            <select value={chosen ? String(chosen.id) : ''} onChange={(e) => chooseProduct(e.target.value)} required>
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
            <Field label={printer ? 'Quantity on the plate' : 'Target quantity'} errors={fieldErrors(error, 'qty_planned')}>
              <input type="number" min={1} inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} />
            </Field>
          )}
        </div>
        {chosen && madeToOrder && (
          <UnitPicker
            key={chosen.id}
            productId={chosen.id}
            version={pickerVersion}
            selected={units}
            onChange={setUnits}
            errors={unitErrors(error)}
          />
        )}
        <p className="muted">The batch number is given by the server when the batch is planned.</p>
        <div className="form-actions">
          <Button type="submit" busy={busy} disabled={!chosen || qtyMissing || (madeToOrder && units.length === 0)}>
            {madeToOrder && units.length > 0 ? `Plan batch of ${units.length}` : 'Plan batch'}
          </Button>
        </div>
      </form>
    </section>
  )
}
