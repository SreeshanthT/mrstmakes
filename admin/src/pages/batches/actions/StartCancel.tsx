import { useState } from 'react'
import { api, formErrorMessage } from '../../../api/client'
import type { Batch, Spool } from '../../../api/types'
import { formatGrams } from '../../../format'
import { useApiData } from '../../../hooks/useApiData'
import { Button } from '../../../ui/Button'
import { ErrorBanner } from '../../../ui/ErrorBanner'

interface SlotRow {
  key: number
  slot: string
  spool: string
}

/**
 * Start a planned batch. Saying which spool feeds each filament number of the sliced job lets a
 * connected printer finish the batch itself (filament and hours from its report).
 */
export function StartAction({ batch, onDone }: { batch: Batch; onDone: (b: Batch) => void }) {
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const spools = useApiData(async (signal) => {
    const all = await api.getAll<Spool>('/spools/', { signal })
    return all.filter((s) => Number(s.grams_left) > 0)
  })
  const [rows, setRows] = useState<SlotRow[]>([{ key: 0, slot: '1', spool: '' }])
  const update = (key: number, change: Partial<SlotRow>) => setRows(rows.map((r) => (r.key === key ? { ...r, ...change } : r)))
  const used = rows.filter((r) => r.spool)
  const slots = used.map((r) => r.slot.trim())
  const problem = slots.some((s) => !/^[1-9][0-9]{0,2}$/.test(s))
    ? 'A filament number is 1, 2, 3 and so on.'
    : new Set(slots).size !== slots.length
      ? 'Each filament number can be used once.'
      : null

  async function start() {
    if (problem) return
    setBusy(true)
    setError(null)
    try {
      const body = used.length ? { spools: used.map((r) => ({ slot: r.slot.trim(), spool: Number(r.spool) })) } : undefined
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
      <fieldset className="spool-rows">
        <legend>Spools on the printer (optional)</legend>
        <p className="muted">
          For a connected printer: which spool feeds each filament of the sliced job (filament 1 for a single colour).
          The printer can then finish the batch with its own filament and time figures.
        </p>
        {rows.map((r, i) => (
          <div className="spool-row" key={r.key}>
            <label>
              Filament number
              <input
                inputMode="numeric"
                value={r.slot}
                onChange={(e) => update(r.key, { slot: e.target.value })}
                aria-label={`Filament number, row ${i + 1}`}
              />
            </label>
            <label>
              Spool for filament {r.slot || i + 1}
              <select value={r.spool} onChange={(e) => update(r.key, { spool: e.target.value })}>
                <option value="">No spool</option>
                {(spools.data ?? []).map((s) => (
                  <option key={s.id} value={s.id}>
                    #{s.id} {s.material} {s.colour} ({formatGrams(s.grams_left)} left)
                  </option>
                ))}
              </select>
            </label>
          </div>
        ))}
        {rows.length < 16 && (
          <button
            type="button"
            className="link-button"
            onClick={() => setRows([...rows, { key: Date.now(), slot: String(rows.length + 1), spool: '' }])}
          >
            Add filament
          </button>
        )}
        {problem && <p className="field-error">{problem}</p>}
      </fieldset>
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
