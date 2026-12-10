import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { Batch, Printer, Run } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime, formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { StatusBadge } from '../../ui/StatusBadge'
import { LiveProgress } from '../printers/live'
import { RunFinishForm } from './RunFinishForm'
import { RunQcForm } from './RunQcForm'
import { RunReview } from './RunReview'
import { batchUnitKind } from './units'

const OUTCOME: Record<string, string> = { finished: 'Finished', failed: 'Failed', stopped: 'Stopped' }

function hours(run: Run): string {
  if (!run.ended_at) return '—'
  const h = (new Date(run.ended_at).getTime() - new Date(run.started_at).getTime()) / 3_600_000
  return `${h.toFixed(2)} h`
}

/**
 * Every print of a batch printed in runs (docs/04 "Plan, assign, print"), newest first, with what it
 * printed. Runs are recorded from connected printers; a printer without a connection is started and
 * finished here.
 */
export function RunsPanel({
  batch,
  printers,
  onChange,
}: {
  batch: Batch
  printers: Map<number, Printer>
  onChange: (message: string) => void
}) {
  const user = useUser()
  const canRun = can(user, PERM.runBatch)
  const canQc = can(user, PERM.qcBatch)
  const lithophane = batchUnitKind(batch) !== null // checked unit by unit
  const showCost = can(user, PERM.viewCosts)
  const [finishing, setFinishing] = useState<number | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState<number | null>(null)
  const runs = [...(batch.runs ?? [])].sort((a, b) => b.id - a.id)
  const printing = new Set(runs.filter((r) => r.status === 'printing').map((r) => r.printer))
  const open = batch.status === 'planned' || batch.status === 'in_progress'
  const idle = (batch.assignments ?? []).filter((a) => !printing.has(a.printer))

  async function act(path: string, body: unknown, message: string) {
    setBusy(true)
    setError(null)
    try {
      await api.post(path, body)
      onChange(message)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel" aria-label="Runs">
      <h2>Runs</h2>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      {canRun && open && idle.length > 0 && (
        <div className="action-row">
          {idle.map((a) => (
            <Button
              key={a.printer}
              variant="secondary"
              busy={busy}
              onClick={() => void act(`/batches/${batch.id}/runs/`, { printer: a.printer }, `A print started on ${a.printer_code}.`)}
            >
              Start a print on {a.printer_code}
            </Button>
          ))}
          <span className="muted">For a printer without a connection; a connected printer starts its runs itself.</span>
        </div>
      )}
      {runs.length === 0 ? (
        <p className="muted">Nothing printed yet.</p>
      ) : (
        <ul className="plain-list run-list">
          {runs.map((r) => {
            const printer = printers.get(r.printer)
            return (
              <li key={r.id} className="run" aria-label={`Run ${r.id}`}>
                <div className="run-head">
                  <strong>{printer?.code ?? `Printer ${r.printer}`}</strong> <StatusBadge status={r.status} />{' '}
                  {r.outcome && <span className="muted">{OUTCOME[r.outcome] ?? r.outcome}</span>}{' '}
                  {r.job_name && <span className="muted">· {r.job_name}</span>}
                </div>
                <div className="muted">
                  {formatDateTime(r.started_at)} → {r.ended_at ? formatDateTime(r.ended_at) : 'printing'} · {hours(r)}
                </div>
                {r.status === 'printing' && printer?.live && <LiveProgress live={printer.live} />}
                {r.usages.length > 0 && (
                  <div>
                    Filament: {r.usages.map((u) => `spool #${u.spool} ${Number(u.grams_used)} g`).join(', ')}
                  </div>
                )}
                {r.lines.length > 0 && (
                  <table className="table compact">
                    <caption className="visually-hidden">Pieces of run {r.id}</caption>
                    <thead>
                      <tr>
                        <th>Part</th>
                        <th className="right">Printed</th>
                        <th className="right">Skipped</th>
                        <th className="right">Good</th>
                        <th className="right">Rejected</th>
                        {showCost && <th className="right">Cost</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {r.lines.map((ln) => (
                        <tr key={ln.id}>
                          <td>{ln.part_name ?? (ln.implicit ? 'Whole product' : ln.object_name || '—')}</td>
                          <td className="right">{ln.qty_printed}</td>
                          <td className="right">{ln.qty_skipped}</td>
                          <td className="right">{r.status === 'qc_done' ? ln.qty_good : '—'}</td>
                          <td className="right">{r.status === 'qc_done' ? ln.qty_rejected : '—'}</td>
                          {showCost && <td className="right">{formatMoney(ln.cost)}</td>}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {showCost && r.filament_cost !== undefined && (
                  <div className="muted">
                    Cost: filament {formatMoney(r.filament_cost)}, electricity {formatMoney(r.electricity_cost)}, wear{' '}
                    {formatMoney(r.wear_cost)}
                  </div>
                )}
                {canRun && r.status === 'needs_review' && (
                  <>
                    <RunReview run={r} productId={batch.product} onDone={() => onChange('Parts saved.')} />
                    {finishing !== r.id && (
                      <Button variant="secondary" onClick={() => setFinishing(r.id)}>
                        Finish run<span className="visually-hidden"> {r.id}</span>
                      </Button>
                    )}
                  </>
                )}
                {canQc && r.status === 'printed' &&
                  (lithophane ? (
                    <p className="muted">Lithophane runs are checked unit by unit when the batch closes.</p>
                  ) : (
                    <RunQcForm run={r} onDone={() => onChange('QC saved. Nothing moves to stock until the batch closes.')} />
                  ))}
                {canRun && r.status === 'printing' && finishing !== r.id && (
                  <div className="action-row">
                    <Button variant="secondary" onClick={() => setFinishing(r.id)}>
                      Finish run<span className="visually-hidden"> {r.id}</span>
                    </Button>
                    {confirming === r.id ? (
                      <>
                        <span>Cancel this print? It cannot be undone.</span>
                        <Button
                          variant="danger"
                          busy={busy}
                          onClick={() => {
                            setConfirming(null)
                            void act(`/runs/${r.id}/cancel/`, undefined, 'Run cancelled.')
                          }}
                        >
                          Yes, cancel run<span className="visually-hidden"> {r.id}</span>
                        </Button>
                        <Button variant="secondary" onClick={() => setConfirming(null)}>
                          Keep it
                        </Button>
                      </>
                    ) : (
                      <button type="button" className="link-button" disabled={busy} onClick={() => setConfirming(r.id)}>
                        Cancel run<span className="visually-hidden"> {r.id}</span>
                      </button>
                    )}
                  </div>
                )}
                {finishing === r.id && (
                  <RunFinishForm
                    run={r}
                    productId={batch.product}
                    onDone={() => {
                      setFinishing(null)
                      onChange('Run finished. Next: QC.')
                    }}
                    onCancel={() => setFinishing(null)}
                  />
                )}
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
