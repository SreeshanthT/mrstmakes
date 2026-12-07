import { useState } from 'react'
import { Link, useParams } from 'react-router'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Address, Customer, Order } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime, formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'
import { ADDRESS, CUSTOMER_FIELDS, cleanAddress } from './customerFields'

/** Change a customer's contact details, address and whether they are active (PATCH /customers/{id}/). */
function EditCustomer({ customer, onSaved, onCancel }: {
  customer: Customer
  onSaved: (c: Customer) => void
  onCancel: () => void
}) {
  const [name, setName] = useState(customer.name)
  const [phone, setPhone] = useState(customer.phone)
  const [email, setEmail] = useState(customer.email)
  const [address, setAddress] = useState<Address>(customer.address_json ?? {})
  const [active, setActive] = useState(customer.active)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function save() {
    setBusy(true)
    setError(null)
    try {
      onSaved(await api.patch<Customer>(`/customers/${customer.id}/`, {
        name: name.trim(), phone: phone.trim(), email: email.trim(), address_json: cleanAddress(address), active,
      }))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <div className="subform" role="group" aria-label="Edit customer">
      <ErrorBanner message={formErrorMessage(error, CUSTOMER_FIELDS)} />
      <div className="form-grid">
        <Field label="Name" errors={fieldErrors(error, 'name')}>
          <input value={name} maxLength={160} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="Phone" errors={fieldErrors(error, 'phone')}>
          <input type="tel" value={phone} maxLength={30} onChange={(e) => setPhone(e.target.value)} />
        </Field>
        <Field label="Email" errors={fieldErrors(error, 'email')}>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </Field>
        {ADDRESS.map((a) => (
          <Field key={a.key} label={a.label} errors={a.key === 'line1' ? fieldErrors(error, 'address_json') : []}>
            <input value={address[a.key] ?? ''} onChange={(e) => setAddress({ ...address, [a.key]: e.target.value })} />
          </Field>
        ))}
      </div>
      <label>
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Active (an inactive
        customer cannot get new orders)
      </label>
      <div className="form-actions">
        <Button onClick={() => void save()} busy={busy} disabled={!name.trim()}>Save</Button>
        <Button variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
      </div>
    </div>
  )
}

/** One customer: contact, address, store account, edit and their orders (#352). */
export default function CustomerPage() {
  const { id = '' } = useParams()
  const user = useUser()
  const loaded = useApiData((signal) => api.get<Customer>(`/customers/${id}/`, { signal }), [id])
  const orders = useApiData(
    (signal) => (can(user, PERM.viewOrders)
      ? api.getAll<Order>('/orders/', { query: { customer: id }, signal })
      : Promise.resolve([] as Order[])),
    [id],
  )
  const [current, setCurrent] = useState<Customer | null>(null)
  const [editing, setEditing] = useState(false)
  const c = current?.id === Number(id) ? current : loaded.data

  if (loaded.loading && !c) return <Loading label="Loading the customer" />
  if (!c) return <ErrorBanner message={formErrorMessage(loaded.error)} onRetry={loaded.reload} />

  const address = ADDRESS.map((a) => c.address_json?.[a.key]).filter(Boolean)
  const orderColumns: Column<Order>[] = [
    { key: 'no', header: 'Order', render: (o) => <Link to={`/orders/${o.id}`}><strong>{o.order_no}</strong></Link> },
    { key: 'channel', header: 'Channel', render: (o) => o.channel_code },
    { key: 'status', header: 'Status', render: (o) => <StatusBadge status={o.status} /> },
    { key: 'total', header: 'Total', align: 'right', render: (o) => formatMoney(o.total) },
    { key: 'placed', header: 'Placed', render: (o) => formatDateTime(o.placed_at) },
  ]

  return (
    <section>
      <p>
        <Link to="/customers">← Customers</Link>
      </p>
      <PageHeader title={c.name} eyebrow="Customer">
        {can(user, PERM.changeCustomer) && !editing && <Button variant="secondary" onClick={() => setEditing(true)}>Edit</Button>}
      </PageHeader>
      {editing ? (
        <EditCustomer customer={c} onCancel={() => setEditing(false)} onSaved={(saved) => {
          setCurrent(saved)
          setEditing(false)
        }} />
      ) : (
        <dl className="facts">
          <div><dt>Phone</dt><dd>{c.phone || '—'}</dd></div>
          <div><dt>Email</dt><dd>{c.email || '—'}</dd></div>
          <div><dt>Address</dt><dd>{address.length ? address.join(', ') : '—'}</dd></div>
          <div><dt>Store account</dt><dd>{c.has_account ? 'Yes: orders on the website signed in' : 'No'}</dd></div>
          <div><dt>Status</dt><dd>{c.active ? 'Active' : 'Inactive'}</dd></div>
        </dl>
      )}
      {can(user, PERM.viewOrders) && (
        <Panel title="Orders">
          <ErrorBanner message={orders.error ? formErrorMessage(orders.error) : null} onRetry={orders.reload} />
          {orders.loading && !orders.data ? (
            <Loading label="Loading orders" />
          ) : (
            <Table caption="Orders of the customer" columns={orderColumns} rows={orders.data ?? []} rowKey={(o) => o.id}
              empty="No orders yet." />
          )}
        </Panel>
      )}
    </section>
  )
}
