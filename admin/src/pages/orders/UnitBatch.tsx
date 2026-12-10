import { useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { Batch } from '../../api/types'
import { Button } from '../../ui/Button'
import { OPEN, planLink, type OrderUnit } from './unitBatches'

/**
 * The batch of a unit on the order page: a link, and with the plan permission "Take out" while the plate is
 * only planned, or "Add to a batch" (a planned plate of the same product, or a new one) while it waits.
 */
export function UnitBatch({
  unit,
  canPlan,
  canView,
  planned,
  onChange,
}: {
  unit: OrderUnit
  canPlan: boolean
  canView: boolean
  /** planned batches, of any product */
  planned: Batch[]
  onChange: () => void
}) {
  const navigate = useNavigate()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>(null)

  async function run(action: () => Promise<unknown>) {
    setBusy(true)
    setError(null)
    try {
      await action()
      onChange()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  const batch = unit.batch
  const onPlate = !!batch && OPEN.includes(batch.status)
  const link = batch && (canView ? <Link to={`/batches/${batch.id}`}>{batch.batch_no}</Link> : batch.batch_no)
  // a plate with a run on it takes no more units
  const choices = planned.filter((b) => b.product === unit.product && !(b.runs ?? []).length)

  return (
    <div className="unit-batch">
      {/* a printed unit keeps its closed batch; one waiting to be (re)printed is on no plate */}
      {onPlate || (batch && !unit.waiting) ? link : <span className="muted">Not in a batch</span>}
      {canPlan && batch?.status === 'planned' && (
        <Button
          variant="secondary"
          busy={busy}
          aria-label={`Take ${unit.unit_code} out of ${batch.batch_no}`}
          onClick={() => void run(() => api.delete(`/batches/${batch.id}/units/${unit.id}/`))}
        >
          Take out
        </Button>
      )}
      {canPlan && unit.waiting && unit.product !== undefined && (
        <select
          aria-label={`Add ${unit.unit_code} to a batch`}
          value=""
          disabled={busy}
          onChange={(e) => {
            const value = e.target.value
            if (value === 'new') navigate(planLink(unit.product!, [unit.id]))
            else if (value) void run(() => api.post(`/batches/${value}/units/`, { units: [unit.id] }))
          }}
        >
          <option value="">Add to a batch…</option>
          {choices.map((b) => (
            <option key={b.id} value={b.id}>
              {b.batch_no} ({b.qty_planned} planned)
            </option>
          ))}
          <option value="new">A new batch</option>
        </select>
      )}
      {error !== null && (
        <div className="field-error" role="alert">
          {formErrorMessage(error)}
        </div>
      )}
    </div>
  )
}
