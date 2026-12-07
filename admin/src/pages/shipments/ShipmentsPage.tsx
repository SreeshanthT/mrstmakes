import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, formErrorMessage, type Page } from '../../api/client'
import type { Shipment } from '../../api/types'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'
import { Tabs } from '../../ui/Tabs'

const SHIPMENT_STATUSES: { value: string; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'created', label: 'Label booked' },
  { value: 'picked_up', label: 'Picked up' },
  { value: 'in_transit', label: 'In transit' },
  { value: 'delivered', label: 'Delivered' },
  { value: 'rto', label: 'Returning (RTO)' },
  { value: 'lost', label: 'Lost' },
]

function query(status: string, search: string, page: number): string {
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  if (search) params.set('search', search)
  if (page > 1) params.set('page', String(page))
  const qs = params.toString()
  return qs ? `?${qs}` : '?'
}

/** Every parcel booked with the courier, newest shipped first (#351). */
export default function ShipmentsPage() {
  const [params, setParams] = useSearchParams()
  const status = SHIPMENT_STATUSES.some((s) => s.value === params.get('status')) ? (params.get('status') ?? '') : ''
  const search = (params.get('search') ?? '').trim()
  const asked = Number.parseInt(params.get('page') ?? '', 10)
  const page = Number.isInteger(asked) && asked > 1 ? asked : 1
  const [typed, setTyped] = useState(search)
  const shipments = useApiData(
    (signal) => api.get<Page<Shipment>>('/shipments/', { query: { status, search, page: page > 1 ? page : undefined }, signal }),
    [status, search, page],
  )

  function submitSearch(event: FormEvent) {
    event.preventDefault()
    setParams(new URLSearchParams(query(status, typed.trim(), 1).slice(1)))
  }

  const columns: Column<Shipment>[] = [
    { key: 'awb', header: 'AWB', render: (s) => <Link to={`/shipments/${s.id}`}><strong>{s.awb}</strong></Link> },
    { key: 'order', header: 'Order', render: (s) => <Link to={`/orders/${s.order}`}>{s.order_no}</Link> },
    { key: 'carrier', header: 'Carrier', render: (s) => s.carrier || '—' },
    { key: 'status', header: 'Status', render: (s) => <StatusBadge status={s.status} /> },
    { key: 'shipped', header: 'Shipped', render: (s) => formatDateTime(s.shipped_at) },
    { key: 'delivered', header: 'Delivered', render: (s) => formatDateTime(s.delivered_at) },
  ]
  const data = shipments.data

  return (
    <section>
      <PageHeader title="Shipments" eyebrow="Sales" />
      <Tabs label="Shipment status"
        tabs={SHIPMENT_STATUSES.map((s) => ({ label: s.label, to: query(s.value, search, 1), active: s.value === status }))} />
      <form className="action-row" role="search" onSubmit={submitSearch}>
        <label className="visually-hidden" htmlFor="shipment-search">Search shipments</label>
        <input id="shipment-search" type="search" placeholder="AWB or order number" value={typed}
          onChange={(e) => setTyped(e.target.value)} />
        <Button type="submit" variant="secondary">Search</Button>
      </form>
      <ErrorBanner message={shipments.error ? formErrorMessage(shipments.error) : null} onRetry={shipments.reload} />
      {shipments.loading && !data ? (
        <Loading label="Loading shipments" />
      ) : shipments.error ? null : (
        <>
          <Table caption="Shipments" columns={columns} rows={data?.results ?? []} rowKey={(s) => s.id}
            empty={status || search ? 'No shipments match.' : 'Nothing shipped yet.'} />
          {data && (data.previous || data.next) && (
            <div className="pager">
              <Button variant="secondary" disabled={!data.previous || shipments.loading}
                onClick={() => setParams(new URLSearchParams(query(status, search, page - 1).slice(1)))}>
                Previous
              </Button>
              <span className="muted">Page {page} · {data.count} shipments</span>
              <Button variant="secondary" disabled={!data.next || shipments.loading}
                onClick={() => setParams(new URLSearchParams(query(status, search, page + 1).slice(1)))}>
                Next
              </Button>
            </div>
          )}
        </>
      )}
    </section>
  )
}
