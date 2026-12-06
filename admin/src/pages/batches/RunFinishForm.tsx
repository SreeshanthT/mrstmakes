import { useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { ProductPart, Run, Spool } from '../../api/types'
import { formatGrams, toLocalInput } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'

interface SpoolRow {
  key: number
  spool: string
  grams: string
}

/**
 * Finish a printing run by hand (docs/06 POST /runs/{id}/finish/): when it ended, finished or failed,
 * the grams per spool, and the pieces that came off the plate, per part or as one quantity.
 */
export function RunFinishForm({
  run,
  productId,
  onDone,
  onCancel,
}: {
  run: Run
  productId: number
  onDone: () => void
  onCancel: () => void
}) {
  const spools = useApiData((signal) => api.getAll<Spool>('/spools/', { signal }))
  const parts = useApiData((signal) => api.get<ProductPart[]>(`/products/${productId}/parts/`, { signal }), [productId])
  const active = (parts.data ?? []).filter((p) => p.active)
  // a waiting run keeps what the printer said: its end time, and a failed or stopped print stays failed
  const waitingRun = run.status === 'needs_review'
  const [endedAt, setEndedAt] = useState(() =>
    toLocalInput(waitingRun && run.ended_at ? new Date(run.ended_at) : new Date()),
  )
  const [outcome, setOutcome] = useState<'finished' | 'failed'>(
    waitingRun && (run.outcome === 'failed' || run.outcome === 'stopped') ? 'failed' : 'finished',
  )
  const resolved = run.lines.length > 0 && run.lines.every((l) => l.part !== null || l.implicit)
  const [rows, setRows] = useState<SpoolRow[]>([{ key: 0, spool: '', grams: '' }])
  const [pieces, setPieces] = useState<Record<number, string>>({})
  const [qty, setQty] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const end = endedAt ? new Date(endedAt) : null
  const timeProblem = !end || Number.isNaN(end.getTime())
    ? 'Enter the end time.'
    : end.getTime() < new Date(run.started_at).getTime()
      ? 'The end is before the start of this run.'
      : end.getTime() > Date.now() + 60_000
        ? 'The end is in the future.'
        : null
  const pieceProblem = [...Object.values(pieces), qty].some((v) => v.trim() !== '' && !/^\d+$/.test(v.trim()))
    ? 'Pieces are whole numbers (0 or more).'
    : null
  // a run waiting for a person whose filament the printer already gave: only the pieces are missing
  const taken = run.status === 'needs_review' && run.usages.length > 0
  const used = taken ? [] : rows.filter((r) => r.spool || r.grams)
  const rowProblem = used.some((r) => !r.spool || !(Number(r.grams) > 0))
    ? 'Each spool row needs a spool and the grams used (more than 0).'
    : new Set(used.map((r) => r.spool)).size !== used.length
      ? 'A spool is listed twice.'
      : outcome === 'finished' && used.length === 0 && !taken
        ? 'Enter the grams used for at least one spool.'
        : null

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (rowProblem || timeProblem || pieceProblem || !end) return
    setBusy(true)
    setError(null)
    const body: Record<string, unknown> = {
      ended_at: end.toISOString(),
      outcome,
      spools: used.map((r) => ({ spool_id: Number(r.spool), grams_used: r.grams.trim() })),
    }
    const anyPieces = active.length ? Object.values(pieces).some((v) => v.trim() !== '') : qty.trim() !== ''
    const keepLines = waitingRun && !anyPieces && (resolved || outcome === 'failed')
    if (keepLines) {
      // the lines already on the run stay (resolved names, the printer's counts)
    } else if (active.length) {
      body.lines = active
        .filter((p) => pieces[p.id] !== undefined && pieces[p.id].trim() !== '')
        .map((p) => ({ part: p.id, qty_printed: Number(pieces[p.id]) }))
    } else if (qty.trim() !== '') {
      body.qty = Number(qty)
    }
    try {
      await api.post(`/runs/${run.id}/finish/`, body)
      onDone()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={submit} noValidate aria-label={`Finish run ${run.id}`} className="panel">
      <h3>Finish this run</h3>
      <ErrorBanner message={formErrorMessage(error, ['ended_at', 'outcome', 'spools', 'lines', 'qty'])} />
      <div className="form-grid">
        <Field label="Ended at" errors={timeProblem ? [timeProblem] : fieldErrors(error, 'ended_at')}>
          <input type="datetime-local" value={endedAt} onChange={(e) => setEndedAt(e.target.value)} required />
        </Field>
        <Field
          label="Outcome"
          errors={fieldErrors(error, 'outcome')}
          hint={waitingRun && run.outcome ? `The printer reported: ${run.outcome}.` : undefined}
        >
          <select value={outcome} onChange={(e) => setOutcome(e.target.value as 'finished' | 'failed')}>
            <option value="finished">Finished</option>
            <option value="failed">Failed (every piece is waste)</option>
          </select>
        </Field>
      </div>
      {taken ? (
        <p className="muted">
          Filament from the printer: {run.usages.map((u) => `spool #${u.spool} ${Number(u.grams_used)} g`).join(', ')}.
        </p>
      ) : (
      <fieldset className="spool-rows">
        <legend>Filament used</legend>
        {spools.error ? <ErrorBanner message={formErrorMessage(spools.error)} onRetry={spools.reload} /> : null}
        {rows.map((r, i) => (
          <div className="spool-row" key={r.key}>
            <label>
              Spool {i + 1}
              <select value={r.spool} onChange={(e) => setRows(rows.map((x) => (x.key === r.key ? { ...x, spool: e.target.value } : x)))}>
                <option value="">Choose a spool</option>
                {(spools.data ?? []).map((s) => (
                  <option key={s.id} value={s.id}>
                    #{s.id} {s.material} {s.colour} ({formatGrams(s.grams_left)} left)
                  </option>
                ))}
              </select>
            </label>
            <label>
              Grams used, spool {i + 1}
              <input
                inputMode="decimal"
                value={r.grams}
                onChange={(e) => setRows(rows.map((x) => (x.key === r.key ? { ...x, grams: e.target.value } : x)))}
              />
            </label>
          </div>
        ))}
        <button type="button" className="link-button" onClick={() => setRows([...rows, { key: rows.length + Date.now(), spool: '', grams: '' }])}>
          Add spool
        </button>
        {rowProblem && <p className="field-error">{rowProblem}</p>}
        {fieldErrors(error, 'spools').length > 0 && <p className="field-error">{fieldErrors(error, 'spools').join(' ')}</p>}
      </fieldset>
      )}
      <fieldset className="spool-rows">
        <legend>Pieces off the plate</legend>
        {waitingRun && resolved && <p className="muted">Leave these empty to keep the pieces already on the run.</p>}
        {waitingRun && run.lines.length > 0 && !resolved && outcome !== 'failed' && (
          <p className="muted">Some object names have no part yet: pick them above, or enter the pieces here.</p>
        )}
        {parts.error ? (
          <ErrorBanner message={formErrorMessage(parts.error)} onRetry={parts.reload} />
        ) : !parts.data ? (
          <Loading label="Loading parts" />
        ) : active.length ? (
          active.map((p) => (
            <label key={p.id}>
              {p.name} pieces
              <input
                inputMode="numeric"
                value={pieces[p.id] ?? ''}
                onChange={(e) => setPieces({ ...pieces, [p.id]: e.target.value })}
              />
            </label>
          ))
        ) : (
          <label>
            Pieces
            <input inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} />
          </label>
        )}
        {pieceProblem && <p className="field-error">{pieceProblem}</p>}
        {[...fieldErrors(error, 'lines'), ...fieldErrors(error, 'qty')].length > 0 && (
          <p className="field-error">{[...fieldErrors(error, 'lines'), ...fieldErrors(error, 'qty')].join(' ')}</p>
        )}
      </fieldset>
      <div className="form-actions">
        <Button type="submit" busy={busy} disabled={!!(rowProblem || timeProblem || pieceProblem) || !parts.data}>
          Finish run
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          Close
        </Button>
      </div>
    </form>
  )
}
