import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, formErrorMessage, type Page } from '../../api/client'
import type { LithophaneStatus, LithophaneUnit } from '../../api/types'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'
import { Tabs } from '../../ui/Tabs'
import { UNIT_STATUS_LABELS } from './unitStatus'

const STATUSES: { value: LithophaneStatus | ''; label: string }[] = [
  { value: '', label: 'All' },
  ...(Object.entries(UNIT_STATUS_LABELS) as [LithophaneStatus, string][]).map(([value, label]) => ({ value, label })),
]

function query(status: string, search: string, page: number): string {
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  if (search) params.set('search', search)
  if (page > 1) params.set('page', String(page))
  const qs = params.toString()
  return qs ? `?${qs}` : '?'
}

/** Every lithophane unit, newest first: photo, preview, approval, printing (docs/04 "Lithophane order"). */
export default function LithophanePage() {
  const [params, setParams] = useSearchParams()
  const status = STATUSES.some((s) => s.value === params.get('status')) ? (params.get('status') ?? '') : ''
  const search = (params.get('search') ?? '').trim()
  const asked = Number.parseInt(params.get('page') ?? '', 10)
  const page = Number.isInteger(asked) && asked > 1 ? asked : 1
  const [typed, setTyped] = useState(search)

  const units = useApiData(
    (signal) =>
      api.get<Page<LithophaneUnit>>('/lithophane/', { query: { status, search, page: page > 1 ? page : undefined }, signal }),
    [status, search, page],
  )

  function submitSearch(event: FormEvent) {
    event.preventDefault()
    setParams(new URLSearchParams(query(status, typed.trim(), 1).slice(1)))
  }

  const columns: Column<LithophaneUnit>[] = [
    {
      key: 'code',
      header: 'Unit',
      render: (u) => (
        <Link to={`/lithophane/${u.id}`}>
          <strong>{u.unit_code}</strong>
        </Link>
      ),
    },
    { key: 'order', header: 'Order', render: (u) => u.order_no },
    { key: 'size', header: 'Size', render: (u) => u.size || '—' },
    { key: 'status', header: 'Status', render: (u) => <StatusBadge status={u.status} /> },
    { key: 'created', header: 'Added', render: (u) => formatDateTime(u.created_at) },
  ]

  const data = units.data
  return (
    <section>
      <PageHeader title="Lithophane" />
      <Tabs
        label="Unit status"
        tabs={STATUSES.map((s) => ({ label: s.label, to: query(s.value, search, 1), active: s.value === status }))}
      />
      <form className="action-row" role="search" onSubmit={submitSearch}>
        <label className="visually-hidden" htmlFor="unit-search">
          Search units
        </label>
        <input
          id="unit-search"
          type="search"
          placeholder="Unit code or order number"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
        <Button type="submit" variant="secondary">
          Search
        </Button>
      </form>
      <ErrorBanner message={units.error ? formErrorMessage(units.error) : null} onRetry={units.reload} />
      {!!units.error && page > 1 && (
        <p>
          <Link to={query(status, search, 1)}>Go to the first page</Link>
        </p>
      )}
      {units.loading && !data ? (
        <Loading label="Loading lithophane units" />
      ) : units.error ? null : (
        <>
          <Table
            caption="Lithophane units"
            columns={columns}
            rows={data?.results ?? []}
            rowKey={(u) => u.id}
            empty={status || search ? 'No units match.' : 'No lithophane units yet. They are made when a lithophane order is confirmed.'}
          />
          {data && (data.previous || data.next) && (
            <div className="pager">
              <Button
                variant="secondary"
                disabled={!data.previous || units.loading}
                onClick={() => setParams(new URLSearchParams(query(status, search, page - 1).slice(1)))}
              >
                Previous
              </Button>
              <span className="muted">
                Page {page} · {data.count} units
              </span>
              <Button
                variant="secondary"
                disabled={!data.next || units.loading}
                onClick={() => setParams(new URLSearchParams(query(status, search, page + 1).slice(1)))}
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
