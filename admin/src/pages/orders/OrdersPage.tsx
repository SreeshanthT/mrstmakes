import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, formErrorMessage, type Page } from '../../api/client'
import type { Order, OrderStatus } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime, formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'
import { Tabs } from '../../ui/Tabs'
import { ORDER_STATUS_LABELS, PAYMENT_LABELS } from './orderStatus'

const STATUSES: { value: OrderStatus | ''; label: string }[] = [
  { value: '', label: 'All' },
  ...(Object.entries(ORDER_STATUS_LABELS) as [OrderStatus, string][]).map(([value, label]) => ({ value, label })),
]

function query(status: string, search: string, page: number): string {
  const params = new URLSearchParams()
  if (status) params.set('status', status)
  if (search) params.set('search', search)
  if (page > 1) params.set('page', String(page))
  const qs = params.toString()
  return qs ? `?${qs}` : '?'
}

/** Orders from every channel, newest first (docs/04 "Order to shipment"). */
export default function OrdersPage() {
  const user = useUser()
  const [params, setParams] = useSearchParams()
  const status = STATUSES.some((s) => s.value === params.get('status')) ? (params.get('status') ?? '') : ''
  const search = (params.get('search') ?? '').trim()
  const asked = Number.parseInt(params.get('page') ?? '', 10)
  const page = Number.isInteger(asked) && asked > 1 ? asked : 1
  const [typed, setTyped] = useState(search)

  const orders = useApiData(
    (signal) =>
      api.get<Page<Order>>('/orders/', {
        query: { status, search, page: page > 1 ? page : undefined },
        signal,
      }),
    [status, search, page],
  )

  function submitSearch(event: FormEvent) {
    event.preventDefault()
    setParams(new URLSearchParams(query(status, typed.trim(), 1).slice(1)))
  }

  const columns: Column<Order>[] = [
    {
      key: 'no',
      header: 'Order',
      render: (o) => (
        <Link to={`/orders/${o.id}`}>
          <strong>{o.order_no}</strong>
        </Link>
      ),
    },
    { key: 'channel', header: 'Channel', render: (o) => o.channel_code },
    { key: 'customer', header: 'Customer', render: (o) => o.customer_name },
    { key: 'status', header: 'Status', render: (o) => <StatusBadge status={o.status} /> },
    { key: 'total', header: 'Total', align: 'right', render: (o) => formatMoney(o.total) },
    {
      key: 'payment',
      header: 'Payment',
      render: (o) =>
        o.payment_status === 'pending' && o.payment_mode === 'offline' && o.status !== 'cancelled'
          ? 'Pay offline'
          : (PAYMENT_LABELS[o.payment_status] ?? o.payment_status),
    },
    { key: 'placed', header: 'Placed', render: (o) => formatDateTime(o.placed_at) },
  ]

  const data = orders.data
  return (
    <section>
      <PageHeader title="Orders">
        {can(user, PERM.addOrder) && can(user, PERM.viewChannels) && can(user, PERM.viewCustomers) && (
          <Link className="btn btn-primary" to="/orders/new">
            New order
          </Link>
        )}
      </PageHeader>
      <Tabs
        label="Order status"
        tabs={STATUSES.map((s) => ({ label: s.label, to: query(s.value, search, 1), active: s.value === status }))}
      />
      <form className="action-row" role="search" onSubmit={submitSearch}>
        <label className="visually-hidden" htmlFor="order-search">
          Search orders
        </label>
        <input
          id="order-search"
          type="search"
          placeholder="Order number, marketplace id or customer"
          value={typed}
          onChange={(e) => setTyped(e.target.value)}
        />
        <Button type="submit" variant="secondary">
          Search
        </Button>
      </form>
      <ErrorBanner message={orders.error ? formErrorMessage(orders.error) : null} onRetry={orders.reload} />
      {!!orders.error && page > 1 && (
        <p>
          <Link to={query(status, search, 1)}>Go to the first page</Link>
        </p>
      )}
      {orders.loading && !data ? (
        <Loading label="Loading orders" />
      ) : orders.error ? null : (
        <>
          <Table
            caption="Orders"
            columns={columns}
            rows={data?.results ?? []}
            rowKey={(o) => o.id}
            empty={status || search ? 'No orders match.' : 'No orders yet.'}
          />
          {data && (data.previous || data.next) && (
            <div className="pager">
              <Button
                variant="secondary"
                disabled={!data.previous || orders.loading}
                onClick={() => setParams(new URLSearchParams(query(status, search, page - 1).slice(1)))}
              >
                Previous
              </Button>
              <span className="muted">
                Page {page} · {data.count} orders
              </span>
              <Button
                variant="secondary"
                disabled={!data.next || orders.loading}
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
