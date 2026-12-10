import { useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../../api/client'
import type { Batch, Lot } from '../../../api/types'
import { Button } from '../../../ui/Button'
import { ErrorBanner } from '../../../ui/ErrorBanner'
import { Panel } from '../../../ui/Panel'
import type { PlateUnit } from '../units'

interface QcAnswer {
  batch: Batch
  lot: Lot | null
}

/** QC for a made-to-order plate (lithophanes or honeycomb pieces): tick the units that failed; the rest pass. No stock lot is made. */
export function UnitQcForm({
  batch,
  units,
  onDone,
}: {
  batch: Batch
  units: PlateUnit[]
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
