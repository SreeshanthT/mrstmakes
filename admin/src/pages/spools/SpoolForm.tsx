import { useState, type ChangeEvent, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Spool } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Panel } from '../../ui/Panel'

const FIELDS = ['material', 'colour', 'brand', 'grams_initial', 'cost_per_kg', 'opened_at'] as const
type Name = (typeof FIELDS)[number]
type Values = Record<Name, string>

function initial(s?: Spool): Values {
  return {
    material: s?.material ?? 'PLA',
    colour: s?.colour ?? '',
    brand: s?.brand ?? '',
    grams_initial: s?.grams_initial ?? '1000',
    cost_per_kg: s?.cost_per_kg ?? '',
    opened_at: s?.opened_at ?? '',
  }
}

/**
 * Add or edit a spool (Owner and Production). Grams left is never typed in: a new spool starts full and
 * only batches reduce it. On edit the full weight is fixed too, because the API sets grams left from it
 * only when the spool is added. The cost per kg is needed to add a spool; on edit only the Owner sees it.
 */
export default function SpoolForm({
  spool,
  showCost,
  onSaved,
  onCancel,
}: {
  spool?: Spool
  showCost: boolean
  onSaved: (s: Spool) => void
  onCancel: () => void
}) {
  const [values, setValues] = useState<Values>(() => initial(spool))
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const set = (name: Name) => (e: ChangeEvent<HTMLInputElement>) => setValues((v) => ({ ...v, [name]: e.target.value }))
  const errors = (name: Name) => fieldErrors(error, name)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const body: Partial<Record<Name, string | null>> = {
      ...values,
      material: values.material.trim(),
      colour: values.colour.trim(),
      brand: values.brand.trim(),
      opened_at: values.opened_at || null,
    }
    if (spool) {
      delete body.grams_initial
      if (!showCost) delete body.cost_per_kg
    }
    try {
      const saved = spool ? await api.patch<Spool>(`/spools/${spool.id}/`, body) : await api.post<Spool>('/spools/', body)
      onSaved(saved)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title={spool ? `Edit spool #${spool.id}` : 'Add spool'}>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, [...FIELDS])} />
        <div className="form-grid">
          <Field label="Material" errors={errors('material')} hint="PLA, PETG and so on">
            <input value={values.material} onChange={set('material')} required />
          </Field>
          <Field label="Colour" errors={errors('colour')}>
            <input value={values.colour} onChange={set('colour')} required />
          </Field>
          <Field label="Brand" errors={errors('brand')}>
            <input value={values.brand} onChange={set('brand')} />
          </Field>
          {spool ? (
            <Field label="Grams when full" hint="Fixed once the spool is added">
              <input value={values.grams_initial} readOnly />
            </Field>
          ) : (
            <Field label="Grams when full" errors={errors('grams_initial')}>
              <input inputMode="decimal" value={values.grams_initial} onChange={set('grams_initial')} required />
            </Field>
          )}
          {(!spool || showCost) && (
            <Field label="Cost per kg (₹)" errors={errors('cost_per_kg')}>
              <input inputMode="decimal" value={values.cost_per_kg} onChange={set('cost_per_kg')} required />
            </Field>
          )}
          <Field label="Opened on" errors={errors('opened_at')}>
            <input type="date" value={values.opened_at} onChange={set('opened_at')} />
          </Field>
        </div>
        {!spool && <p className="muted">A new spool starts full; batches reduce the grams left.</p>}
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            {spool ? 'Save spool' : 'Add spool'}
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}
