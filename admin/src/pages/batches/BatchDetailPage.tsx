import { Link, useParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { Batch } from '../../api/types'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { loadLookups, printerCode, productLabel } from './lookups'

/** One batch. The run actions (start, finish, QC, cancel) are added by issue #71. */
export default function BatchDetailPage() {
  const { id } = useParams()
  const batch = useApiData((signal) => api.get<Batch>(`/batches/${id}/`, { signal }), [id])
  const lookups = useApiData(loadLookups)

  if (batch.loading && !batch.data) return <Loading label="Loading batch" />
  if (!batch.data) {
    return (
      <section>
        <PageHeader title="Batch">
          <Link to="/batches">Back to batches</Link>
        </PageHeader>
        <ErrorBanner message={formErrorMessage(batch.error)} onRetry={batch.reload} />
      </section>
    )
  }
  const b = batch.data
  return (
    <section>
      <PageHeader title={b.batch_no}>
        <Link to="/batches">Back to batches</Link>
      </PageHeader>
      <ErrorBanner message={batch.error ? formErrorMessage(batch.error) : null} onRetry={batch.reload} />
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
    </section>
  )
}
