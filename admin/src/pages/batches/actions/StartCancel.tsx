import { useState } from 'react'
import { api, formErrorMessage } from '../../../api/client'
import type { Batch } from '../../../api/types'
import { Button } from '../../../ui/Button'
import { ErrorBanner } from '../../../ui/ErrorBanner'
import { batchUnitKind } from '../units'

/** Cancel a batch with nothing printed yet, after a confirmation step. */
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
        {(batch.assignments ?? []).length > 0 && ' Its printers are unassigned.'}
        {batchUnitKind(batch) !== null && ' Its units go back to the queue.'} This cannot be undone.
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
