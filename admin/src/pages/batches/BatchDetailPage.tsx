import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { Batch, LithophaneUnit, Lot } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime, formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { CancelAction, StartAction } from './actions/StartCancel'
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
  const reloadIsNewer = loaded.data && (!latest || loaded.data.version >= latest.version) && !loaded.loading
  const b = reloadIsNewer ? loaded.data!.batch : (latest?.batch ?? loaded.data?.batch ?? null)

  const canSeeUnits = can(user, PERM.viewLithophane)
  const needsUnits = canQc && canSeeUnits && b?.status === 'printed' && b.lithophane_units.length > 0
  const units = useApiData(
    (signal) =>
      needsUnits ? api.getAll<LithophaneUnit>('/lithophane/', { query: { batch: id }, signal }) : Promise.resolve([]),
    [id, version, needsUnits],
  )

  /** Show the batch the action returned at once, then read it again from the server. */
  function done(next: Batch, message: string | null) {
    const nextVersion = version + 1
    setLatest({ batch: next, version: nextVersion })
    setNotice(message)
    setVersion(nextVersion)
  }

  function qcDone({ batch, lot }: { batch: Batch; lot: Lot | null }) {
    let message = `QC saved: ${batch.qty_good} good, ${batch.qty_rejected} rejected.`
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

  const product = lookups.data?.products.get(b.product)
  const madeToOrder = product ? product.tracking_level === 'unit' : b.lithophane_units.length > 0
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
          <dt>Printer</dt>
          <dd>{printerCode(lookups.data, b.printer)}</dd>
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

      {canRun && b.status === 'planned' && <StartAction batch={b} onDone={(next) => done(next, 'Printing started.')} />}
      {canRun && b.status === 'printing' && <FinishForm batch={b} onDone={(next) => done(next, 'Printing finished. Next: QC.')} />}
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
      {canRun && (b.status === 'planned' || b.status === 'printing') && (
        <div className="danger-zone">
          {/* the timeline announces the cancellation, so no notice is added */}
          <CancelAction batch={b} onDone={(next) => done(next, null)} />
        </div>
      )}

      {showCost && (b.status === 'printed' || b.status === 'qc_done') && <CostPanel batchId={b.id} version={version} />}
    </section>
  )
}
