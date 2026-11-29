import { useState } from 'react'
import { api, formErrorMessage } from '../../../api/client'
import type { Batch, Printer } from '../../../api/types'
import { Button } from '../../../ui/Button'
import { ErrorBanner } from '../../../ui/ErrorBanner'
import { Field } from '../../../ui/Field'
import { useSpoolSlots } from './SpoolSlots'

/**
 * The printers a batch prints on (docs/04 "Plan, assign, print"): every print on them becomes a run of
 * the batch. A printer works for one batch at a time; assigning it here moves it from another batch.
 */
export function AssignPrinters({
  batch,
  printers,
  onDone,
}: {
  batch: Batch
  printers: Printer[]
  onDone: (b: Batch | null) => void
}) {
  const [printer, setPrinter] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const slots = useSpoolSlots(
    'Spools on the printer',
    'Which spool feeds each filament of the sliced job, so the printer can record its filament by itself.',
  )
  const assigned = batch.assignments ?? []
  const choices = printers.filter((p) => p.active && p.status !== 'maintenance' && !assigned.some((a) => a.printer === p.id))

  async function assign() {
    if (slots.problem || !printer) return
    setBusy(true)
    setError(null)
    try {
      onDone(await api.post<Batch>(`/batches/${batch.id}/assign-printer/`, { printer: Number(printer), spools: slots.body }))
      setPrinter('')
      slots.reset() // the next printer's spools are its own
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  async function unassign(printerId: number) {
    setBusy(true)
    setError(null)
    try {
      await api.post(`/printers/${printerId}/unassign/`)
      onDone(null)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel" aria-label="Printers">
      <h2>Printers</h2>
      <ErrorBanner message={formErrorMessage(error, ['spools', 'printer'])} />
      {assigned.length === 0 ? (
        <p className="muted">No printer prints for this batch yet.</p>
      ) : (
        <ul className="plain-list">
          {assigned.map((a) => (
            <li key={a.printer}>
              {a.printer_code}{' '}
              <button type="button" className="link-button" disabled={busy} onClick={() => void unassign(a.printer)}>
                Unassign<span className="visually-hidden"> {a.printer_code}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="action-row">
        <Field label="Assign a printer" hint="A printer that prints for another batch moves to this one.">
          <select value={printer} onChange={(e) => setPrinter(e.target.value)}>
            <option value="">Choose a printer</option>
            {choices.map((p) => (
              <option key={p.id} value={p.id}>
                {p.code} · {p.name}
              </option>
            ))}
          </select>
        </Field>
        {slots.fieldset}
        <Button onClick={() => void assign()} busy={busy} disabled={!printer || !!slots.problem}>
          Assign printer
        </Button>
      </div>
    </section>
  )
}
