import { useState, type FormEvent } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { Run } from '../../api/types'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'

/**
 * QC of one printed run (docs/04 step 4): good and rejected pieces per line, adding up to the pieces
 * printed less those skipped. A failed or stopped run is all rejected. No stock moves until the close.
 */
export function RunQcForm({ run, onDone }: { run: Run; onDone: () => void }) {
  const failed = run.outcome === 'failed' || run.outcome === 'stopped'
  const [counts, setCounts] = useState<Record<number, { good: string; rejected: string }>>(() =>
    Object.fromEntries(run.lines.map((l) => [l.id, { good: String(l.qty_printed - l.qty_skipped), rejected: '0' }])),
  )
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  const problems = run.lines
    .map((l) => {
      const c = counts[l.id]
      const good = Number(c.good)
      const rejected = Number(c.rejected)
      if (!/^\d+$/.test(c.good.trim()) || !/^\d+$/.test(c.rejected.trim())) return `${label(l)}: whole numbers only.`
      if (good + rejected !== l.qty_printed - l.qty_skipped) {
        return `${label(l)}: good plus rejected must be ${l.qty_printed - l.qty_skipped}.`
      }
      return null
    })
    .filter(Boolean) as string[]

  async function send(body: unknown) {
    setBusy(true)
    setError(null)
    try {
      await api.post(`/runs/${run.id}/qc/`, body)
      onDone()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (problems.length) return
    void send({
      lines: run.lines.map((l) => ({ line: l.id, qty_good: Number(counts[l.id].good), qty_rejected: Number(counts[l.id].rejected) })),
    })
  }

  if (failed) {
    return (
      <div className="action-row" role="group" aria-label={`QC run ${run.id}`}>
        <ErrorBanner message={formErrorMessage(error)} />
        <span>This print {run.outcome === 'failed' ? 'failed' : 'was stopped'}: every piece is rejected and its cost is waste.</span>
        <Button busy={busy} onClick={() => void send({})}>
          Record QC: all rejected
        </Button>
      </div>
    )
  }

  return (
    <form onSubmit={submit} noValidate aria-label={`QC run ${run.id}`} className="qc-run">
      <ErrorBanner message={formErrorMessage(error, ['lines'])} />
      {run.lines.map((l) => (
        <div className="spool-row" key={l.id}>
          <span>
            <strong>{label(l)}</strong> <span className="muted">({l.qty_printed - l.qty_skipped} to check)</span>
          </span>
          <label>
            Good
            <input
              inputMode="numeric"
              aria-label={`${label(l)} good`}
              value={counts[l.id].good}
              onChange={(e) => setCounts({ ...counts, [l.id]: { ...counts[l.id], good: e.target.value } })}
            />
          </label>
          <label>
            Rejected
            <input
              inputMode="numeric"
              aria-label={`${label(l)} rejected`}
              value={counts[l.id].rejected}
              onChange={(e) => setCounts({ ...counts, [l.id]: { ...counts[l.id], rejected: e.target.value } })}
            />
          </label>
        </div>
      ))}
      {problems.length > 0 && (
        <p className="field-error" role="alert">
          {problems.join(' ')}
        </p>
      )}
      <Button type="submit" busy={busy} disabled={problems.length > 0}>
        Save QC
      </Button>
    </form>
  )
}

function label(l: Run['lines'][number]): string {
  return l.part_name ?? (l.implicit ? 'Pieces' : l.object_name || 'Pieces')
}
