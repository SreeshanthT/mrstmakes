import { useCallback, useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { Batch, Lot, Printer } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime, formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { usePolling } from '../../hooks/usePolling'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { AssignPrinters } from './actions/AssignPrinters'
import { CancelAction } from './actions/StartCancel'
import { BatchSummary } from './BatchSummary'
import { RunsPanel } from './RunsPanel'
import { UnitQcForm } from './actions/QcForm'
import { CostPanel } from './CostPanel'
import { loadLookups, productLabel } from './lookups'
import { Timeline } from './Timeline'
import { UNIT_LABEL, UNIT_VIEW_PERM, batchUnitCodes, batchUnitKind, loadUnits } from './units'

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

/** One batch: its printers, its runs, the summary and the close, or cancel. */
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

  const unitKind = b ? batchUnitKind(b) : null
  const canSeeUnits = can(user, unitKind ? UNIT_VIEW_PERM[unitKind] : PERM.viewLithophane)
  const runs = b?.runs ?? []
  // a made-to-order batch closes with its unit QC once a run is printed and nothing prints or waits
  const unitsQc = !!b && b.status === 'in_progress' && unitKind !== null &&
    runs.some((r) => r.status === 'printed') && !runs.some((r) => r.status === 'printing' || r.status === 'needs_review')
  const needsUnits = canQc && canSeeUnits && unitsQc
  const units = useApiData(
    (signal) =>
      needsUnits && unitKind ? loadUnits(unitKind, { batch: id }, signal) : Promise.resolve([]),
    [id, version, needsUnits, unitKind],
  )

  // while a run prints: its printers' live state, and the batch (runs end by themselves)
  const runPrinting = runs.some((r) => r.status === 'printing')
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

  const open = b.status === 'planned' || b.status === 'in_progress'
  return (
    <section>
      <PageHeader title={b.batch_no}>
        <Link to="/batches">Back to batches</Link>
      </PageHeader>
      <Timeline status={b.status} />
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
          <dt>Printers</dt>
          <dd>{(b.assignments ?? []).map((a) => a.printer_code).join(', ') || 'None assigned'}</dd>
        </div>
        <div>
          <dt>Product</dt>
          <dd>{productLabel(lookups.data, b.product)}</dd>
        </div>
        <div>
          <dt>Planned</dt>
          <dd>{b.qty_planned}</dd>
        </div>
        {b.status === 'closed' && (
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
        {unitKind && (
          <div>
            <dt>{UNIT_LABEL[unitKind]}</dt>
            <dd>{batchUnitCodes(b).join(', ')}</dd>
          </div>
        )}
      </dl>

      {canRun && open && (
        <AssignPrinters
          batch={b}
          printers={[...(lookups.data?.printers.values() ?? [])]}
          onDone={(next) => (next ? done(next, 'Printer assigned.') : (setNotice('Printer unassigned.'), loaded.reload()))}
        />
      )}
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
      {(b.status === 'in_progress' || b.status === 'closed') && (
        <BatchSummary batch={b} version={version} onClosed={(next, message) => done(next, message)} />
      )}
      {canQc && unitsQc &&
        (!canSeeUnits ? (
          <p className="muted">QC of these units needs access to their list. Ask the Owner.</p>
        ) : units.error ? (
          <ErrorBanner message={formErrorMessage(units.error)} onRetry={units.reload} />
        ) : units.loading || !units.data ? (
          <Loading label="Loading units" />
        ) : (
          <>
            <p className="muted">Saving the unit QC closes the batch and frees its printers. Print every unit first.</p>
            <UnitQcForm batch={b} units={units.data} onDone={qcDone} />
          </>
        ))}
      {canRun && open && (
        <div className="danger-zone">
          {/* the timeline announces the cancellation, so no notice is added */}
          <CancelAction batch={b} onDone={(next) => done(next, null)} />
        </div>
      )}

      {showCost && (b.status === 'in_progress' || b.status === 'closed') && <CostPanel batchId={b.id} version={version} />}
    </section>
  )
}
