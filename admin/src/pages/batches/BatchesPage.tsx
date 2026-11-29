import { Link, useSearchParams } from 'react-router'
import { api, formErrorMessage, type Page } from '../../api/client'
import type { Batch, BatchStatus } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'
import { Tabs } from '../../ui/Tabs'
import { loadLookups, printerCode, productLabel } from './lookups'

const STATUSES: { value: BatchStatus | ''; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'planned', label: 'Planned' },
  { value: 'printing', label: 'Printing' },
  { value: 'printed', label: 'Printed' },
  { value: 'qc_done', label: 'QC done' },
  { value: 'in_progress', label: 'In progress' },
  { value: 'closed', label: 'Closed' },
  { value: 'cancelled', label: 'Cancelled' },
]

function query(status: string, page: number): string {
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  if (page > 1) params.set('page', String(page))
  const qs = params.toString()
  return qs ? `?${qs}` : '?'
}

export default function BatchesPage() {
  const user = useUser()
  const [params, setParams] = useSearchParams()
  const status = STATUSES.some((s) => s.value === params.get('status')) ? (params.get('status') ?? '') : ''
  const asked = Number.parseInt(params.get('page') ?? '', 10)
  const page = Number.isInteger(asked) && asked > 1 ? asked : 1

  const batches = useApiData(
    (signal) => api.get<Page<Batch>>('/batches/', { query: { status, page: page > 1 ? page : undefined }, signal }),
    [status, page],
  )
  const lookups = useApiData(loadLookups)

  const columns: Column<Batch>[] = [
    {
      key: 'no',
      header: 'Batch',
      render: (b) => (
        <Link to={`/batches/${b.id}`}>
          <strong>{b.batch_no}</strong>
        </Link>
      ),
    },
    {
      key: 'printer',
      header: 'Printer',
      // a batch printed in runs: the printers assigned to it
      render: (b) =>
        b.printer === null ? (b.assignments ?? []).map((a) => a.printer_code).join(', ') || '—' : printerCode(lookups.data, b.printer),
    },
    { key: 'product', header: 'Product', render: (b) => productLabel(lookups.data, b.product) },
    { key: 'status', header: 'Status', render: (b) => <StatusBadge status={b.status} /> },
    { key: 'planned', header: 'Planned', align: 'right', render: (b) => b.qty_planned },
    { key: 'good', header: 'Good', align: 'right', render: (b) => (b.status === 'qc_done' ? b.qty_good : '—') },
    { key: 'rejected', header: 'Rejected', align: 'right', render: (b) => (b.status === 'qc_done' ? b.qty_rejected : '—') },
    { key: 'started', header: 'Started', render: (b) => formatDateTime(b.started_at) },
    { key: 'ended', header: 'Ended', render: (b) => formatDateTime(b.ended_at) },
  ]

  const data = batches.data
  return (
    <section>
      <PageHeader title="Batches">
        {can(user, PERM.planBatch) && (
          <Link className="btn btn-primary" to="/batches/new">
            Plan batch
          </Link>
        )}
      </PageHeader>
      <Tabs
        label="Batch status"
        tabs={STATUSES.map((s) => ({ label: s.label, to: query(s.value, 1), active: s.value === status }))}
      />
      <ErrorBanner message={batches.error ? formErrorMessage(batches.error) : null} onRetry={batches.reload} />
      {!!batches.error && page > 1 && (
        <p>
          <Link to={query(status, 1)}>Go to the first page</Link>
        </p>
      )}
      {batches.loading && !data ? (
        <Loading label="Loading batches" />
      ) : batches.error ? null : (
        <>
          <Table
            caption="Batches"
            columns={columns}
            rows={data?.results ?? []}
            rowKey={(b) => b.id}
            empty={status ? 'No batches with this status.' : 'No batches yet. Plan the first one.'}
          />
          {data && (data.previous || data.next) && (
            <div className="pager">
              <Button
                variant="secondary"
                disabled={!data.previous || batches.loading}
                onClick={() => setParams(new URLSearchParams(query(status, page - 1).slice(1)))}
              >
                Previous
              </Button>
              <span className="muted">
                Page {page} · {data.count} batches
              </span>
              <Button
                variant="secondary"
                disabled={!data.next || batches.loading}
                onClick={() => setParams(new URLSearchParams(query(status, page + 1).slice(1)))}
              >
                Next
              </Button>
            </div>
          )}
        </>
      )}
    </section>
  )
}
