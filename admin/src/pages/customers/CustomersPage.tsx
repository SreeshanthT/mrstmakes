import { useState, type FormEvent } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, formErrorMessage, type Page } from '../../api/client'
import type { Customer } from '../../api/types'
import { formatDateTime } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import { Tabs } from '../../ui/Tabs'

/** The list's tabs and the API filter each sends. */
const VIEWS: { value: string; label: string; query: Record<string, string> }[] = [
  { value: '', label: 'Active', query: { active: 'true' } },
  { value: 'account', label: 'With store account', query: { has_account: 'true', active: 'true' } },
  { value: 'inactive', label: 'Inactive', query: { active: 'false' } },
]

function query(view: string, search: string, page: number): string {
  const params = new URLSearchParams()
  if (view) params.set('view', view)
  if (search) params.set('search', search)
  if (page > 1) params.set('page', String(page))
  const qs = params.toString()
  return qs ? `?${qs}` : '?'
}

/** Everyone who ordered or was added by staff, with their order count (#352). */
export default function CustomersPage() {
  const [params, setParams] = useSearchParams()
  const view = VIEWS.find((v) => v.value === params.get('view')) ?? VIEWS[0]
  const search = (params.get('search') ?? '').trim()
  const asked = Number.parseInt(params.get('page') ?? '', 10)
  const page = Number.isInteger(asked) && asked > 1 ? asked : 1
  const [typed, setTyped] = useState(search)
  const customers = useApiData(
    (signal) => api.get<Page<Customer>>('/customers/', {
      query: { ...view.query, search, page: page > 1 ? page : undefined }, signal,
    }),
    [view.value, search, page],
  )

  function submitSearch(event: FormEvent) {
    event.preventDefault()
    setParams(new URLSearchParams(query(view.value, typed.trim(), 1).slice(1)))
  }

  const columns: Column<Customer>[] = [
    { key: 'name', header: 'Name', render: (c) => <Link to={`/customers/${c.id}`}><strong>{c.name}</strong></Link> },
    { key: 'phone', header: 'Phone', render: (c) => c.phone || '—' },
    { key: 'email', header: 'Email', render: (c) => c.email || '—' },
    { key: 'account', header: 'Store account', render: (c) => (c.has_account ? 'Yes' : '—') },
    { key: 'orders', header: 'Orders', align: 'right', render: (c) => c.orders_count ?? 0 },
    { key: 'last', header: 'Last order', render: (c) => formatDateTime(c.last_order_at) },
  ]
  const data = customers.data

  return (
    <section>
      <PageHeader title="Customers" eyebrow="Sales" />
      <Tabs label="Customers" tabs={VIEWS.map((v) => ({ label: v.label, to: query(v.value, search, 1), active: v.value === view.value }))} />
      <form className="action-row" role="search" onSubmit={submitSearch}>
        <label className="visually-hidden" htmlFor="customer-search">Search customers</label>
        <input id="customer-search" type="search" placeholder="Name, phone or email" value={typed}
          onChange={(e) => setTyped(e.target.value)} />
        <Button type="submit" variant="secondary">Search</Button>
      </form>
      <ErrorBanner message={customers.error ? formErrorMessage(customers.error) : null} onRetry={customers.reload} />
      {customers.loading && !data ? (
        <Loading label="Loading customers" />
      ) : customers.error ? null : (
        <>
          <Table caption="Customers" columns={columns} rows={data?.results ?? []} rowKey={(c) => c.id}
            empty={search ? 'No customers match.' : 'No customers here.'} />
          {data && (data.previous || data.next) && (
            <div className="pager">
              <Button variant="secondary" disabled={!data.previous || customers.loading}
                onClick={() => setParams(new URLSearchParams(query(view.value, search, page - 1).slice(1)))}>
                Previous
              </Button>
              <span className="muted">Page {page} · {data.count} customers</span>
              <Button variant="secondary" disabled={!data.next || customers.loading}
                onClick={() => setParams(new URLSearchParams(query(view.value, search, page + 1).slice(1)))}>
                Next
              </Button>
            </div>
          )}
        </>
      )}
    </section>
  )
}
