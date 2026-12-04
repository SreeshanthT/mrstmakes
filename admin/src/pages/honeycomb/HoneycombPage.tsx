import { Link, useSearchParams } from 'react-router'
import { api, formErrorMessage, type Page } from '../../api/client'
import type { HoneycombStatus, HoneycombUnit } from '../../api/types'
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

const HONEYCOMB_STATUS_LABELS: Record<HoneycombStatus, string> = {
  awaiting_build: 'Awaiting build',
  built: 'Ready to print',
  printing: 'Printing',
  done: 'Done',
  cancelled: 'Cancelled',
}

const STATUSES: { value: HoneycombStatus | ''; label: string }[] = [
  { value: '', label: 'All' },
  ...(Object.entries(HONEYCOMB_STATUS_LABELS) as [HoneycombStatus, string][]).map(([value, label]) => ({
    value,
    label,
  })),
]

function query(status: string, page: number): string {
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  if (page > 1) params.set('page', String(page))
  const qs = params.toString()
  return qs ? `?${qs}` : '?'
}

/** Every honeycomb piece, newest first: ready to print once paid, then printing and done (docs/honeycomb.md). */
export default function HoneycombPage() {
  const user = useUser()
  const [params, setParams] = useSearchParams()
  const status = STATUSES.some((s) => s.value === params.get('status')) ? (params.get('status') ?? '') : ''
  const asked = Number.parseInt(params.get('page') ?? '', 10)
  const page = Number.isInteger(asked) && asked > 1 ? asked : 1

  const units = useApiData(
    (signal) =>
      api.get<Page<HoneycombUnit>>('/honeycomb/units/', {
        query: { status, page: page > 1 ? page : undefined },
        signal,
      }),
    [status, page],
  )

  const columns: Column<HoneycombUnit>[] = [
    {
      key: 'thumb',
      header: 'Preview',
      render: (u) =>
        u.thumb_url ? (
          <img className="unit-thumb" src={u.thumb_url} alt={`Preview of ${u.unit_code}`} />
        ) : (
          <span className="muted">—</span>
        ),
    },
    {
      key: 'code',
      header: 'Unit',
      render: (u) => (
        <>
          <Link to={`/honeycomb/${u.id}`}>
            <strong>{u.unit_code}</strong>
          </Link>
          {u.legacy_number && <span className="muted"> ({u.legacy_number})</span>}
        </>
      ),
    },
    {
      key: 'order',
      header: 'Order',
      render: (u) =>
        can(user, PERM.viewOrders) ? <Link to={`/orders/${u.order.id}`}>{u.order.order_no}</Link> : u.order.order_no,
    },
    {
      key: 'frame',
      header: 'Frame',
      render: (u) => [u.frame.name, u.frame.orient].filter(Boolean).join(', ') || '—',
    },
    { key: 'status', header: 'Status', render: (u) => <StatusBadge status={u.status} /> },
    { key: 'created', header: 'Added', render: (u) => formatDateTime(u.created_at) },
  ]

  const data = units.data
  return (
    <section>
      <PageHeader title="Honeycomb" />
      <Tabs
        label="Unit status"
        tabs={STATUSES.map((s) => ({ label: s.label, to: query(s.value, 1), active: s.value === status }))}
      />
      <ErrorBanner message={units.error ? formErrorMessage(units.error) : null} onRetry={units.reload} />
      {units.loading && !data ? (
        <Loading label="Loading honeycomb units" />
      ) : units.error ? null : (
        <>
          <Table
            caption="Honeycomb units"
            columns={columns}
            rows={data?.results ?? []}
            rowKey={(u) => u.id}
            empty={status ? 'No units match.' : 'No honeycomb pieces yet. They are made when an order is paid.'}
          />
          {data && (data.previous || data.next) && (
            <div className="pager">
              <Button
                variant="secondary"
                disabled={!data.previous || units.loading}
                onClick={() => setParams(new URLSearchParams(query(status, page - 1).slice(1)))}
              >
                Previous
              </Button>
              <span className="muted">
                Page {page} · {data.count} units
              </span>
              <Button
                variant="secondary"
                disabled={!data.next || units.loading}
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
