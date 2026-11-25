import { useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../../api/client'
import type { Batch, LithophaneUnit, Lot } from '../../../api/types'
import { Button } from '../../../ui/Button'
import { ErrorBanner } from '../../../ui/ErrorBanner'
import { Field } from '../../../ui/Field'
import { Panel } from '../../../ui/Panel'

interface QcAnswer {
  batch: Batch
  lot: Lot | null
}

/** QC for a stock product: good and rejected must add up to what the plate held. */
export function CountedQcForm({ batch, onDone }: { batch: Batch; onDone: (answer: QcAnswer) => void }) {
  const [good, setGood] = useState(String(batch.qty_planned))
  const [rejected, setRejected] = useState('0')
  const [location, setLocation] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    const g = Number(good)
    const r = Number(rejected)
    if (!Number.isInteger(g) || !Number.isInteger(r) || g < 0 || r < 0 || good === '' || rejected === '') {
      setProblem('Enter whole numbers of 0 or more.')
      return
    }
    if (g + r !== batch.qty_planned) {
      setProblem(`Good plus rejected must be ${batch.qty_planned}, the units on the plate (now ${g + r}).`)
      return
    }
    setProblem(null)
    setBusy(true)
    setError(null)
    try {
      onDone(await api.post<QcAnswer>(`/batches/${batch.id}/qc/`, { qty_good: g, qty_rejected: r, location: location.trim() }))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title="Quality check">
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, ['qty_good', 'qty_rejected', 'location'])} />
        <div className="form-grid">
          <Field label="Good units" errors={fieldErrors(error, 'qty_good')}>
            <input type="number" min={0} inputMode="numeric" value={good} onChange={(e) => setGood(e.target.value)} />
          </Field>
          <Field label="Rejected units" errors={fieldErrors(error, 'qty_rejected')}>
            <input type="number" min={0} inputMode="numeric" value={rejected} onChange={(e) => setRejected(e.target.value)} />
          </Field>
          <Field label="Shelf location" errors={fieldErrors(error, 'location')} hint="Where the good units are stored">
            <input value={location} onChange={(e) => setLocation(e.target.value)} />
          </Field>
        </div>
        {problem && (
          <p className="field-error" role="alert">
            {problem}
          </p>
        )}
        <p className="muted">Good units go into stock; rejected ones are paid for by the good units.</p>
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            Save QC
          </Button>
        </div>
      </form>
    </Panel>
  )
}

/** QC for a lithophane plate: tick the units that failed; the rest pass. No stock lot is made. */
export function UnitQcForm({
  batch,
  units,
  onDone,
}: {
  batch: Batch
  units: LithophaneUnit[]
  onDone: (answer: QcAnswer) => void
}) {
  const [failed, setFailed] = useState<number[]>([])
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const toggle = (id: number) => setFailed((f) => (f.includes(id) ? f.filter((x) => x !== id) : [...f, id]))

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onDone(await api.post<QcAnswer>(`/batches/${batch.id}/qc/`, { rejected_units: failed }))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title="Quality check">
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, ['rejected_units'])} />
        <fieldset className="unit-picker">
          <legend>Tick the units that failed</legend>
          <ul>
            {units.map((u) => (
              <li key={u.id}>
                <label className="checkbox">
                  <input type="checkbox" checked={failed.includes(u.id)} onChange={() => toggle(u.id)} />
                  <strong>{u.unit_code}</strong> {u.order_no}
                </label>
              </li>
            ))}
          </ul>
          {fieldErrors(error, 'rejected_units').length > 0 && (
            <div className="field-error">{fieldErrors(error, 'rejected_units').join(' ')}</div>
          )}
        </fieldset>
        <p className="muted">
          {failed.length === 0
            ? `All ${units.length} pass.`
            : `${units.length - failed.length} pass, ${failed.length} go back for a reprint.`}
        </p>
        <div className="form-actions">
          <Button type="submit" busy={busy} disabled={units.length === 0}>
            Save QC
          </Button>
        </div>
      </form>
    </Panel>
  )
}
