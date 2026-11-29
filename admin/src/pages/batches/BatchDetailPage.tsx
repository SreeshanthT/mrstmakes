import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { Batch, LithophaneUnit, Lot, Printer, PrinterReport } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime, formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { usePolling } from '../../hooks/usePolling'
import { LiveBadge, LiveDetails, LiveProgress } from '../printers/live'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { AssignPrinters } from './actions/AssignPrinters'
import { CancelAction, StartAction } from './actions/StartCancel'
import { BatchSummary } from './BatchSummary'
import { RunsPanel } from './RunsPanel'
import { FinishForm } from './actions/FinishForm'
import { CountedQcForm, UnitQcForm } from './actions/QcForm'
import { CostPanel } from './CostPanel'
import { loadLookups, printerCode, productLabel } from './lookups'
import { Timeline } from './Timeline'

/** The route: a new page (and fresh state) for every batch id. */
export default function BatchDetailRoute() {
  const { id = '' } = useParams()
  return <BatchDetailPage key={id} id={id} />
}

interface Snapshot {
  batch: Batch
  /** the action count this batch was read after */
  version: number
}

/** One batch, with the action its status allows: start, finish, QC or cancel. */
function BatchDetailPage({ id }: { id: string }) {
  const user = useUser()
  const showCost = can(user, PERM.viewCosts)
  const canRun = can(user, PERM.runBatch)
  const canQc = can(user, PERM.qcBatch)
  const [version, setVersion] = useState(0)
  // what the last action returned; newer than any load made before that action
  const [latest, setLatest] = useState<Snapshot | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const loaded = useApiData(
    async (signal): Promise<Snapshot> => ({ batch: await api.get<Batch>(`/batches/${id}/`, { signal }), version }),
    [id, version],
  )
  const lookups = useApiData(loadLookups)
  // the loaded batch wins once it was read after the last action, also while a poll reloads it
  const reloadIsNewer = loaded.data && (!latest || loaded.data.version >= latest.version)
  const b = reloadIsNewer ? loaded.data!.batch : (latest?.batch ?? loaded.data?.batch ?? null)

  const canSeeUnits = can(user, PERM.viewLithophane)
  // a lithophane batch printed in runs closes with its unit QC once nothing prints or waits (#111)
  const unitsQcInRuns = !!b && b.printer === null && b.status === 'in_progress' && b.lithophane_units.length > 0 &&
    (b.runs ?? []).some((r) => r.status === 'printed') &&
    !(b.runs ?? []).some((r) => r.status === 'printing' || r.status === 'needs_review')
  const needsUnits = canQc && canSeeUnits && (b?.status === 'printed' || unitsQcInRuns) && b!.lithophane_units.length > 0
  const units = useApiData(
    (signal) =>
      needsUnits ? api.getAll<LithophaneUnit>('/lithophane/', { query: { batch: id }, signal }) : Promise.resolve([]),
    [id, version, needsUnits],
  )

  // while printing on a connected printer: its live state, and the batch itself (the printer may finish it)
  const printerId = b?.printer
  const followed = b?.status === 'printing' && b.printer !== null && lookups.data?.printers.get(b.printer)?.connection === 'bambu_lan'
  const livePrinter = useApiData(
    (signal) => (followed && printerId ? api.get<Printer>(`/printers/${printerId}/`, { signal }) : Promise.resolve(null)),
    [followed, printerId],
  )
  const reloadLive = useCallback(() => {
    livePrinter.reload()
    loaded.reload()
  }, [livePrinter, loaded])
  usePolling(reloadLive, { enabled: !!followed, busy: livePrinter.loading || loaded.loading })
  // a batch printed in runs: while a run prints, its printers' live state and the batch (runs end by themselves)
  const runPrinting = !!b && b.printer === null && (b.runs ?? []).some((r) => r.status === 'printing')
  const runPrinters = useApiData(
    (signal) => (runPrinting ? api.getAll<Printer>('/printers/', { signal }) : Promise.resolve([] as Printer[])),
    [runPrinting],
  )
  const reloadRuns = useCallback(() => {
    runPrinters.reload()
    loaded.reload()
  }, [runPrinters, loaded])
  usePolling(reloadRuns, { enabled: runPrinting, busy: runPrinters.loading || loaded.loading })

  /** Show the batch the action returned at once, then read it again from the server. */
  function done(next: Batch, message: string | null) {
    const nextVersion = version + 1
    setLatest({ batch: next, version: nextVersion })
    setNotice(message)
    setVersion(nextVersion)
  }

  function qcDone({ batch, lot }: { batch: Batch; lot: Lot | null }) {
    let message = `${batch.status === 'closed' ? 'Batch closed. ' : ''}QC saved: ${batch.qty_good} good, ${batch.qty_rejected} rejected.`
    if (lot) {
      message += ` ${lot.on_hand} units added to stock${lot.location ? ` at ${lot.location}` : ''}`
      message += showCost && lot.unit_cost ? `, ${formatMoney(lot.unit_cost)} each.` : '.'
    }
    done(batch, message)
  }

  if (!b) {
    if (loaded.loading) return <Loading label="Loading batch" />
    return (
      <section>
        <PageHeader title="Batch">
          <Link to="/batches">Back to batches</Link>
        </PageHeader>
        <ErrorBanner message={formErrorMessage(loaded.error)} onRetry={loaded.reload} />
      </section>
    )
  }

  const inRuns = b.printer === null  // printed in runs on its assigned printers (P1.8)
  const product = lookups.data?.products.get(b.product)
  const madeToOrder = product ? product.tracking_level === 'unit' : b.lithophane_units.length > 0
  return (
    <section>
      <PageHeader title={b.batch_no}>
        <Link to="/batches">Back to batches</Link>
      </PageHeader>
      <Timeline status={b.status} inRuns={inRuns} />
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      <ErrorBanner message={loaded.error ? formErrorMessage(loaded.error) : null} onRetry={loaded.reload} />
      <dl className="facts">
        <div>
          <dt>Status</dt>
          <dd>
            <StatusBadge status={b.status} />
          </dd>
        </div>
        <div>
          <dt>{inRuns ? 'Printers' : 'Printer'}</dt>
          <dd>
            {inRuns
              ? (b.assignments ?? []).map((a) => a.printer_code).join(', ') || 'None assigned'
              : printerCode(lookups.data, b.printer)}
          </dd>
        </div>
        <div>
          <dt>Product</dt>
          <dd>{productLabel(lookups.data, b.product)}</dd>
        </div>
        <div>
          <dt>Planned</dt>
          <dd>{b.qty_planned}</dd>
        </div>
        {b.status === 'qc_done' && (
          <div>
            <dt>Good / rejected</dt>
            <dd>
              {b.qty_good} / {b.qty_rejected}
            </dd>
          </div>
        )}
        <div>
          <dt>Started</dt>
          <dd>{formatDateTime(b.started_at)}</dd>
        </div>
        <div>
          <dt>Ended</dt>
          <dd>{formatDateTime(b.ended_at)}</dd>
        </div>
        {b.lithophane_units.length > 0 && (
          <div>
            <dt>Lithophane units</dt>
            <dd>{b.lithophane_units.join(', ')}</dd>
          </div>
        )}
      </dl>

      {followed && livePrinter.data && (
        <section className="panel live-panel" aria-label="Printer now">
          <div>
            <h2>Printer now</h2>
            <LiveBadge printer={livePrinter.data} />
            <LiveDetails live={livePrinter.data.live} />
          </div>
          <LiveProgress live={livePrinter.data.live} />
          <p className="muted">When the printer finishes this job, the batch is finished from its report.</p>
        </section>
      )}
      {hasReport(b) && <FromPrinter report={b.printer_report as PrinterReport} finishedBy={b.finished_by ?? ''} />}

      {canRun && inRuns && (b.status === 'planned' || b.status === 'in_progress') && (
        <AssignPrinters
          batch={b}
          printers={[...(lookups.data?.printers.values() ?? [])]}
          onDone={(next) => (next ? done(next, 'Printer assigned.') : (setNotice('Printer unassigned.'), loaded.reload()))}
        />
      )}
      {inRuns && (
        <RunsPanel
          batch={b}
          printers={
            new Map([
              ...(lookups.data?.printers ?? new Map()),
              ...(runPrinters.data ?? []).map((p) => [p.id, p] as [number, Printer]),
            ])
          }
          onChange={(message) => {
            setNotice(message)
            loaded.reload()
          }}
        />
      )}
      {canRun && !inRuns && b.status === 'planned' && <StartAction batch={b} onDone={(next) => done(next, 'Printing started.')} />}
      {canRun && b.status === 'printing' && <FinishForm key={reportKey(b)} batch={b} onDone={(next) => done(next, 'Printing finished. Next: QC.')} />}
      {inRuns && (b.status === 'in_progress' || b.status === 'closed') && <BatchSummary batch={b} version={version} onClosed={(next, message) => done(next, message)} />}
      {canQc && unitsQcInRuns && canSeeUnits && units.data && (
        <>
          <p className="muted">Saving the unit QC closes the batch and frees its printers. Print every unit first.</p>
          <UnitQcForm batch={b} units={units.data} onDone={qcDone} />
        </>
      )}
      {canQc &&
        b.status === 'printed' &&
        (madeToOrder ? (
          !canSeeUnits ? (
            <p className="muted">QC of lithophane units needs access to the lithophane list. Ask the Owner.</p>
          ) : units.error ? (
            <ErrorBanner message={formErrorMessage(units.error)} onRetry={units.reload} />
          ) : units.loading || !units.data ? (
            <Loading label="Loading units" />
          ) : (
            <UnitQcForm batch={b} units={units.data} onDone={qcDone} />
          )
        ) : (
          <CountedQcForm batch={b} onDone={qcDone} />
        ))}
      {canRun && (b.status === 'planned' || b.status === 'printing' || b.status === 'in_progress') && (
        <div className="danger-zone">
          {/* the timeline announces the cancellation, so no notice is added */}
          <CancelAction batch={b} onDone={(next) => done(next, null)} />
        </div>
      )}

      {showCost && (b.status === 'printed' || b.status === 'qc_done' || (inRuns && (b.status === 'in_progress' || b.status === 'closed'))) && (
        <CostPanel batchId={b.id} version={version} />
      )}
    </section>
  )
}

/** A new key when the printer's end report arrives, so the Finish form is filled in from it. */
function reportKey(b: Batch): string {
  return b.printer_report && 'ended_at' in b.printer_report ? b.printer_report.ended_at : 'manual'
}

function hasReport(b: Batch): boolean {
  return !!b.printer_report && 'ended_at' in b.printer_report
}

const PENDING: Record<string, string> = {
  no_estimate: 'the printer gave no filament estimate for this job',
  no_filament_used: 'no filament was used',
  spools_not_matched: 'not every filament has a spool from Start',
  spool_too_low: 'a spool has less filament left than the job used',
}

/** What the printer said at the end of the job, and why a person must confirm it, if so. */
function FromPrinter({ report, finishedBy }: { report: PrinterReport; finishedBy: string }) {
  const grams = Object.entries(report.grams ?? {})
  return (
    <section className="panel" aria-label="From the printer">
      <h2>From the printer</h2>
      {report.pending_reason && finishedBy !== 'manual' && (
        <p className="alert-text" role="status">
          Confirm below: {PENDING[report.pending_reason] ?? report.pending_reason}. The Finish form is filled in with the
          printer&apos;s figures.
        </p>
      )}
      <dl className="facts facts-compact">
        <div>
          <dt>Job</dt>
          <dd>{report.state === 'stopped' ? 'Stopped on the printer' : report.state === 'failed' ? 'Failed' : 'Finished'}</dd>
        </div>
        <div>
          <dt>Ended</dt>
          <dd>{formatDateTime(report.ended_at)}</dd>
        </div>
        <div>
          <dt>Print time</dt>
          <dd>{report.hours} h</dd>
        </div>
        <div>
          <dt>Printed</dt>
          <dd>{report.progress_pct} %</dd>
        </div>
        <div>
          <dt>Filament</dt>
          <dd>{grams.length ? grams.map(([slot, g]) => `filament ${slot}: ${g} g`).join(', ') : '—'}</dd>
        </div>
        {finishedBy && (
          <div>
            <dt>Finished by</dt>
            <dd>{finishedBy === 'printer' ? 'The printer' : 'Hand'}</dd>
          </div>
        )}
      </dl>
    </section>
  )
}
