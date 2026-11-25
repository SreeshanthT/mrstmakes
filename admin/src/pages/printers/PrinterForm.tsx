import { useState, type ChangeEvent, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Printer } from '../../api/types'
import { formatMoney, wearRatePerHour } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Panel } from '../../ui/Panel'

const FIELDS = [
  'code', 'name', 'model', 'serial_no', 'avg_watts', 'purchase_cost', 'resale_value', 'parts_budget', 'life_hours',
  'active',
] as const

interface Values {
  code: string
  name: string
  model: string
  serial_no: string
  avg_watts: string
  purchase_cost: string
  resale_value: string
  parts_budget: string
  life_hours: string
  active: boolean
}

function initial(p?: Printer): Values {
  return {
    code: p?.code ?? '',
    name: p?.name ?? '',
    model: p?.model ?? '',
    serial_no: p?.serial_no ?? '',
    avg_watts: String(p?.avg_watts ?? 100),
    purchase_cost: p?.purchase_cost ?? '0',
    resale_value: p?.resale_value ?? '0',
    parts_budget: p?.parts_budget ?? '0',
    life_hours: String(p?.life_hours ?? 5000),
    active: p?.active ?? true,
  }
}

/** Add or edit a printer (Owner only). The wear fields set the per-hour wear cost of every batch it prints. */
export default function PrinterForm({
  printer,
  onSaved,
  onCancel,
}: {
  printer?: Printer
  onSaved: (p: Printer) => void
  onCancel: () => void
}) {
  const [values, setValues] = useState<Values>(() => initial(printer))
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const set = (name: keyof Values) => (e: ChangeEvent<HTMLInputElement>) =>
    setValues((v) => ({ ...v, [name]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))
  const errors = (name: string) => fieldErrors(error, name)

  const rate = wearRatePerHour({ ...values, life_hours: Number(values.life_hours) })

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    const body = {
      ...values,
      code: values.code.trim(),
      name: values.name.trim(),
      avg_watts: values.avg_watts === '' ? null : Number(values.avg_watts),
      life_hours: values.life_hours === '' ? null : Number(values.life_hours),
    }
    try {
      const saved = printer
        ? await api.patch<Printer>(`/printers/${printer.id}/`, body)
        : await api.post<Printer>('/printers/', body)
      onSaved(saved)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title={printer ? `Edit printer ${printer.code}` : 'Add printer'}>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, [...FIELDS])} />
        <div className="form-grid">
          <Field label="Code" errors={errors('code')} hint="For example A1-02">
            <input value={values.code} onChange={set('code')} required />
          </Field>
          <Field label="Name" errors={errors('name')}>
            <input value={values.name} onChange={set('name')} required />
          </Field>
          <Field label="Model" errors={errors('model')}>
            <input value={values.model} onChange={set('model')} />
          </Field>
          <Field label="Serial number" errors={errors('serial_no')}>
            <input value={values.serial_no} onChange={set('serial_no')} />
          </Field>
          <Field label="Average watts" errors={errors('avg_watts')} hint="Used for the electricity cost">
            <input type="number" min={0} inputMode="numeric" value={values.avg_watts} onChange={set('avg_watts')} />
          </Field>
        </div>

        <h3 className="form-section">Wear (depreciation)</h3>
        <div className="form-grid">
          <Field label="Purchase cost (₹)" errors={errors('purchase_cost')}>
            <input inputMode="decimal" value={values.purchase_cost} onChange={set('purchase_cost')} />
          </Field>
          <Field label="Spare parts budget (₹)" errors={errors('parts_budget')} hint="Nozzles, plates, belts over its life">
            <input inputMode="decimal" value={values.parts_budget} onChange={set('parts_budget')} />
          </Field>
          <Field label="Resale value (₹)" errors={errors('resale_value')}>
            <input inputMode="decimal" value={values.resale_value} onChange={set('resale_value')} />
          </Field>
          <Field label="Life in print hours" errors={errors('life_hours')}>
            <input type="number" min={1} inputMode="numeric" value={values.life_hours} onChange={set('life_hours')} />
          </Field>
        </div>
        <p className="muted" aria-live="polite">
          Wear per print hour: <strong>{rate !== null && Number.isFinite(rate) ? `${formatMoney(rate)}/h` : '—'}</strong>
        </p>

        <label className="checkbox">
          <input type="checkbox" checked={values.active} onChange={set('active')} /> Active
        </label>
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            {printer ? 'Save printer' : 'Add printer'}
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}
