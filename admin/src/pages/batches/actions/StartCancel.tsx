import { useState } from 'react'
import { api, formErrorMessage } from '../../../api/client'
import type { Batch } from '../../../api/types'
import { Button } from '../../../ui/Button'
import { ErrorBanner } from '../../../ui/ErrorBanner'
import { useSpoolSlots } from './SpoolSlots'

/**
 * Start a planned batch. Saying which spool feeds each filament number of the sliced job lets a
 * connected printer finish the batch itself (filament and hours from its report).
 */
export function StartAction({ batch, onDone }: { batch: Batch; onDone: (b: Batch) => void }) {
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const slots = useSpoolSlots(
    'Spools on the printer (optional)',
    'For a connected printer: which spool feeds each filament of the sliced job (filament 1 for a single colour). ' +
      'The printer can then finish the batch with its own filament and time figures.',
  )
  const problem = slots.problem

  async function start() {
    if (problem) return
    setBusy(true)
    setError(null)
    try {
      const body = slots.body.length ? { spools: slots.body } : undefined
      onDone(await api.post<Batch>(`/batches/${batch.id}/start/`, body))
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="action-row start-action">
      <ErrorBanner message={formErrorMessage(error, ['spools'])} />
      {slots.fieldset}
      <Button onClick={() => void start()} busy={busy} disabled={!!problem}>
        Start printing
      </Button>
      <span className="muted">The printer is marked busy until the batch is finished or cancelled.</span>
    </div>
  )
}

/** Cancel a planned or printing batch, after a confirmation step. */
export function CancelAction({ batch, onDone }: { batch: Batch; onDone: (b: Batch) => void }) {
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function cancel() {
    setBusy(true)
    setError(null)
    try {
      onDone(await api.post<Batch>(`/batches/${batch.id}/cancel/`))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  if (!confirming) {
    return (
      <Button variant="danger" onClick={() => setConfirming(true)}>
        Cancel batch
      </Button>
    )
  }
  return (
    <div className="confirm" role="group" aria-label="Confirm cancel">
      <ErrorBanner message={formErrorMessage(error)} />
      <p>
        Cancel {batch.batch_no}?
        {batch.status === 'printing' && ' The printer is freed.'}
        {batch.lithophane_units.length > 0 && ' Its lithophane units go back to the queue.'} This cannot be undone.
      </p>
      <div className="form-actions">
        <Button variant="danger" onClick={() => void cancel()} busy={busy}>
          Yes, cancel the batch
        </Button>
        <Button variant="secondary" onClick={() => setConfirming(false)} disabled={busy}>
          Keep it
        </Button>
      </div>
    </div>
  )
}
