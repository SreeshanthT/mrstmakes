import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { Batch, LithophaneUnit, Lot } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { canSeeCosts } from '../../auth/roles'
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

/** One batch, with the action its status allows: start, finish, QC or cancel. */
export default function BatchDetailPage() {
  const { id } = useParams()
  const user = useUser()
  const showCost = canSeeCosts(user.role)
  const [version, setVersion] = useState(0)
  const [latest, setLatest] = useState<Batch | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const loaded = useApiData((signal) => api.get<Batch>(`/batches/${id}/`, { signal }), [id, version])
  const lookups = useApiData(loadLookups)
  // the batch an action returned is shown until the reload after it arrives
  const fresh = latest && String(latest.id) === id ? latest : null
  const b = (loaded.loading || !loaded.data) && fresh ? fresh : loaded.data
  const hasUnits = (b?.lithophane_units.length ?? 0) > 0
  const units = useApiData(
    (signal) =>
      hasUnits ? api.getAll<LithophaneUnit>('/lithophane/', { query: { batch: id }, signal }) : Promise.resolve([]),
    [id, version, hasUnits],
  )

  /** Show the batch the action returned at once, then reload it (and its units and cost) from the server. */
  function done(next: Batch, message: string | null = null) {
    setLatest(next)
    setNotice(message)
    setVersion((v) => v + 1)
  }

  function qcDone({ batch, lot }: { batch: Batch; lot: Lot | null }) {
    let message = `QC saved: ${batch.qty_good} good, ${batch.qty_rejected} rejected.`
    if (lot) {
      message += ` ${lot.on_hand} units added to stock${lot.location ? ` at ${lot.location}` : ''}`
      message += showCost ? ` at ${formatMoney(lot.unit_cost)} each.` : '.'
    }
    done(batch, message)
  }

  if (loaded.loading && !b) return <Loading label="Loading batch" />
  if (!b) {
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
  const madeToOrder = product ? product.tracking_level === 'unit' : hasUnits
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
        {hasUnits && (
          <div>
            <dt>Lithophane units</dt>
            <dd>{b.lithophane_units.join(', ')}</dd>
          </div>
        )}
      </dl>

      {b.status === 'planned' && <StartAction batch={b} onDone={(next) => done(next, 'Printing started.')} />}
      {b.status === 'printing' && <FinishForm batch={b} onDone={(next) => done(next, 'Printing finished. Next: QC.')} />}
      {b.status === 'printed' &&
        (madeToOrder ? (
          units.loading && !units.data ? (
            <Loading label="Loading units" />
          ) : (
            <UnitQcForm batch={b} units={units.data ?? []} onDone={qcDone} />
          )
        ) : (
          <CountedQcForm batch={b} onDone={qcDone} />
        ))}
      {(b.status === 'planned' || b.status === 'printing') && (
        <div className="danger-zone">
          <CancelAction batch={b} onDone={(next) => done(next, 'Batch cancelled.')} />
        </div>
      )}

      {showCost && b.status !== 'planned' && b.status !== 'cancelled' && <CostPanel batchId={b.id} version={version} />}
    </section>
  )
}
