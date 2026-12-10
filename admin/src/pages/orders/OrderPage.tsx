import { useRef, useState } from 'react'
import PrintDetails from './PrintDetails'
import { Link, useNavigate, useParams } from 'react-router'
import { ApiError, api, formErrorMessage } from '../../api/client'
import { newIdempotencyKey } from '../../api/idempotency'
import type { Batch, HoneycombUnit, LithophaneUnit, OrderDetail, Shortfall } from '../../api/types'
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
import { CANCELLABLE, METHOD_LABELS, PAYMENT_LABELS, canRecordPayment } from './orderStatus'
import RecordPaymentPanel from './RecordPaymentPanel'
import { ShipCard } from './ShipCard'
import { UnitBatch } from './UnitBatch'
import { isWaiting, planLink, type OrderUnit } from './unitBatches'

function shortfalls(error: unknown): Shortfall[] {
  if (!(error instanceof ApiError) || error.code !== 'insufficient_stock') return []
  const items = (error.fields as { items?: unknown }).items
  return Array.isArray(items) ? (items as Shortfall[]) : []
}

/**
 * Confirm or cancel. Each attempt carries one Idempotency-Key, kept until the action succeeds, so a retry
 * after a lost answer replays the first result instead of running the action twice.
 */
function useOrderAction(
  orderId: string,
  action: 'confirm' | 'cancel',
  onDone: (o: OrderDetail) => void,
  onStale: () => void,
) {
  const key = useRef<string | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  async function run() {
    key.current ??= newIdempotencyKey()
    setBusy(true)
    setError(null)
    try {
      const order = await api.post<OrderDetail>(`/orders/${orderId}/${action}/`, undefined, {
        headers: { 'Idempotency-Key': key.current },
      })
      key.current = null
      onDone(order)
    } catch (err) {
      setError(err)
      // someone else moved the order meanwhile: show its real status and buttons
      if (err instanceof ApiError && err.code === 'wrong_status') onStale()
    } finally {
      setBusy(false)
    }
  }
  return { run, error, busy, clear: () => setError(null) }
}

const SHORTFALL_COLUMNS: Column<Shortfall>[] = [
  { key: 'sku', header: 'Product', render: (s) => s.sku },
  { key: 'requested', header: 'Ordered', align: 'right', render: (s) => s.requested },
  { key: 'available', header: 'Available', align: 'right', render: (s) => s.available },
  { key: 'short', header: 'Short', align: 'right', render: (s) => s.shortfall },
]

export default function OrderPage() {
  const { id = '' } = useParams()
  const user = useUser()
  const navigate = useNavigate()
  const canViewUnits = can(user, PERM.viewLithophane)
  const order = useApiData((signal) => api.get<OrderDetail>(`/orders/${id}/`, { signal }), [id])
  const [current, setCurrent] = useState<OrderDetail | null>(null)
  const o = current?.id === Number(id) ? current : order.data
  const units = useApiData(
    (signal) =>
      canViewUnits && o && o.status !== 'new'
        ? api.getAll<LithophaneUnit>('/lithophane/', { query: { order: id }, signal })
        : Promise.resolve([] as LithophaneUnit[]),
    [canViewUnits, id, o?.status],
  )
  const canViewHoneycomb = can(user, PERM.viewHoneycomb)
  const honeycomb = useApiData(
    (signal) =>
      canViewHoneycomb && o && o.status !== 'new' && o.items.some((i) => !i.from_stock)
        ? api.getAll<HoneycombUnit>('/honeycomb/units/', { query: { order: id }, signal })
        : Promise.resolve([] as HoneycombUnit[]),
    [canViewHoneycomb, id, o?.status, o?.items.some((i) => !i.from_stock)],
  )
  const canViewBatches = can(user, PERM.viewBatches)
  // staff who plan batches map the order's units onto plates here (#373)
  const canPlan = can(user, PERM.planBatch) && canViewBatches
  const litho: OrderUnit[] = (units.data ?? []).map((u) => ({
    id: u.id,
    unit_code: u.unit_code,
    product: u.product,
    batch: u.batch != null ? { id: u.batch, batch_no: u.batch_no ?? `#${u.batch}`, status: u.batch_status ?? 'closed' } : null,
    waiting: !!o && isWaiting(u.status, ['approved', 'rejected'], o.status, u.batch_status),
  }))
  const pieces: OrderUnit[] = (honeycomb.data ?? []).map((u) => ({
    id: u.id,
    unit_code: u.unit_code,
    product: u.product,
    batch: u.batch ?? null,
    waiting: !!o && isWaiting(u.status, ['built'], o.status, u.batch?.status),
  }))
  const anyWaiting = [...litho, ...pieces].some((u) => u.waiting)
  const planned = useApiData(
    (signal) =>
      canPlan && anyWaiting
        ? api.getAll<Batch>('/batches/', { query: { status: 'planned' }, signal })
        : Promise.resolve([] as Batch[]),
    [canPlan, anyWaiting],
  )
  const reloadUnits = () => {
    units.reload()
    honeycomb.reload()
    planned.reload()
  }
  const batchCell = (unit: OrderUnit | undefined) =>
    unit && (
      <UnitBatch
        unit={unit}
        canPlan={canPlan}
        canView={canViewBatches}
        planned={planned.data ?? []}
        onChange={reloadUnits}
      />
    )
  /** "Plan a batch" per product with units waiting: New batch with them ticked. */
  const planLinks = (rows: OrderUnit[]) => {
    if (!canPlan) return null
    const byProduct = new Map<number, number[]>()
    for (const u of rows) {
      if (u.waiting && u.product !== undefined) byProduct.set(u.product, [...(byProduct.get(u.product) ?? []), u.id])
    }
    if (!byProduct.size) return null
    const sku = (product: number) => o?.items.find((i) => i.product === product)?.sku ?? String(product)
    return (
      <p className="action-row">
        {[...byProduct].map(([product, ids]) => (
          <Link key={product} className="btn btn-secondary" to={planLink(product, ids)}>
            Plan a batch for {ids.length} waiting{byProduct.size > 1 ? ` (${sku(product)})` : ''}
          </Link>
        ))}
      </p>
    )
  }
  const [confirmingCancel, setConfirmingCancel] = useState(false)
  const [notConfirmed, setNotConfirmed] = useState(false)
  const done = (next: OrderDetail) => {
    setCurrent(next)
    setConfirmingCancel(false)
    setNotConfirmed(next.payment_result === 'paid_not_confirmed')
  }
  const stale = () => {
    setCurrent(null)
    setConfirmingCancel(false)
    order.reload()
  }
  const confirm = useOrderAction(id, 'confirm', done, stale)
  const cancel = useOrderAction(id, 'cancel', done, stale)

  if (order.loading && !o) return <Loading label="Loading the order" />
  if (!o) {
    return (
      <section>
        <PageHeader title="Order">
          <Link to="/orders">Back to orders</Link>
        </PageHeader>
        <ErrorBanner message={formErrorMessage(order.error)} onRetry={order.reload} />
      </section>
    )
  }

  const short = shortfalls(confirm.error)
  const itemColumns: Column<OrderDetail['items'][number]>[] = [
    { key: 'sku', header: 'Product', render: (i) => <>{i.name} <span className="muted">{i.sku}</span></> },
    // what packing does with the line (#341): pick it from stock, or wait for the piece made for this order
    { key: 'kind', header: 'Packing', render: (i) => (i.from_stock ? 'From stock' : 'Made to order') },
    { key: 'qty', header: 'Qty', align: 'right', render: (i) => i.qty },
    { key: 'price', header: 'Unit price', align: 'right', render: (i) => formatMoney(i.unit_price) },
    { key: 'gst', header: 'GST %', align: 'right', render: (i) => i.gst_rate },
  ]
  const unitColumns: Column<LithophaneUnit>[] = [
    {
      key: 'code',
      header: 'Unit',
      render: (u) => (
        <Link to={`/lithophane/${u.id}`}>
          <strong>{u.unit_code}</strong>
        </Link>
      ),
    },
    { key: 'size', header: 'Size', render: (u) => u.size || '—' },
    { key: 'status', header: 'Status', render: (u) => <StatusBadge status={u.status} /> },
    { key: 'batch', header: 'Batch', render: (u) => batchCell(litho.find((x) => x.id === u.id)) },
  ]
  const honeycombColumns: Column<HoneycombUnit>[] = [
    {
      key: 'code',
      header: 'Piece',
      render: (u) => (
        <Link to={`/honeycomb/${u.id}`}>
          <strong>{u.unit_code}</strong>
        </Link>
      ),
    },
    { key: 'frame', header: 'Frame', render: (u) => u.frame.name || '—' },
    { key: 'status', header: 'Status', render: (u) => <StatusBadge status={u.status} /> },
    { key: 'batch', header: 'Batch', render: (u) => batchCell(pieces.find((x) => x.id === u.id)) },
  ]

  return (
    <section>
      {can(user, PERM.viewAudit) && (
        <p>
          <Link to={`/audit?table=sales_salesorder&row=${o.id}`}>History</Link>
        </p>
      )}
      <PageHeader title={o.order_no}>
        <Link to="/orders">Back to orders</Link>
      </PageHeader>
      <ErrorBanner message={order.error && current ? formErrorMessage(order.error) : null} onRetry={order.reload} />
      <div className="panel">
        <dl className="facts">
          <dt>Status</dt>
          <dd>
            <StatusBadge status={o.status} />
          </dd>
          <dt>Channel</dt>
          <dd>
            {o.channel_code}
            {o.channel_order_ref && o.channel_order_ref !== o.order_no && ` · ${o.channel_order_ref}`}
          </dd>
          <dt>Customer</dt>
          <dd>{can(user, PERM.viewCustomers) ? <Link to={`/customers/${o.customer}`}>{o.customer_name}</Link> : o.customer_name}{o.customer_has_account && <span className="muted"> · Store account</span>}</dd>
          <dt>Placed</dt>
          <dd>{formatDateTime(o.placed_at)}</dd>
          <dt>Payment</dt>
          <dd>
            {PAYMENT_LABELS[o.payment_status] ?? o.payment_status}
            {o.payment_method && ` · ${METHOD_LABELS[o.payment_method] ?? o.payment_method}`}
            {o.payment_status === 'pending' && o.payment_mode === 'offline' && ' · to be paid on WhatsApp or Instagram'}
            {o.payment_status === 'pending' && o.payment_mode === 'razorpay' && ' · to be paid online (Razorpay)'}
            {o.payment_id?.startsWith('manual:') && o.payment_id !== 'manual:cash' && (
              <>
                {' · '}
                <code>{o.payment_id.slice('manual:'.length)}</code>
              </>
            )}
          </dd>
          {o.payment_ref && (
            <>
              <dt>Payment reference</dt>
              <dd>
                <code>{o.payment_ref}</code>
                {o.payment_id && (
                  <>
                    {' · '}
                    <code>{o.payment_id}</code>
                  </>
                )}
              </dd>
            </>
          )}
          {o.paid_at && (
            <>
              <dt>Paid</dt>
              <dd>{formatDateTime(o.paid_at)}</dd>
            </>
          )}
          <dt>Subtotal</dt>
          <dd>{formatMoney(o.subtotal)}</dd>
          <dt>Shipping</dt>
          <dd>{formatMoney(o.shipping_fee)}</dd>
          <dt>GST</dt>
          <dd>{formatMoney(o.gst_amount)}</dd>
          <dt>Total</dt>
          <dd>
            <strong>{formatMoney(o.total)}</strong>
          </dd>
        </dl>
      </div>

      {notConfirmed && (
        <div className="error-banner" role="alert">
          <p>The payment is recorded, but the order could not be confirmed (for example, stock is short). Confirm
            it by hand.</p>
        </div>
      )}
      {canRecordPayment(o) && can(user, PERM.recordPayment) && (o.status !== 'new' || can(user, PERM.confirmOrder)) && (
        <RecordPaymentPanel order={o} onDone={done} onStale={stale} />
      )}

      {(o.status === 'new' && can(user, PERM.confirmOrder)) || (CANCELLABLE.includes(o.status) && can(user, PERM.cancelOrder)) ? (
        <section className="panel" aria-label="Actions">
          <ErrorBanner message={short.length ? null : formErrorMessage(confirm.error)} />
          {short.length > 0 && (
            <div className="error-banner" role="alert">
              <p>Not enough stock to confirm. Print more, or change the order.</p>
              <Table caption="Stock short" columns={SHORTFALL_COLUMNS} rows={short} rowKey={(s) => s.order_item_id} />
            </div>
          )}
          {confirmingCancel ? (
            <div className="confirm" role="group" aria-label="Confirm cancel">
              <ErrorBanner message={formErrorMessage(cancel.error)} />
              <p>
                Cancel {o.order_no}? Reserved stock is given back
                {o.status !== 'new' && ' and its lithophane units stop'}. This cannot be undone.
              </p>
              <div className="form-actions">
                <Button variant="danger" onClick={() => void cancel.run()} busy={cancel.busy}>
                  Yes, cancel the order
                </Button>
                <Button
                  variant="secondary"
                  onClick={() => {
                    setConfirmingCancel(false)
                    cancel.clear()
                  }}
                  disabled={cancel.busy}
                >
                  Keep it
                </Button>
              </div>
            </div>
          ) : (
            <div className="form-actions">
              {o.status === 'new' && can(user, PERM.confirmOrder) && (
                <Button onClick={() => void confirm.run()} busy={confirm.busy}>
                  Confirm order
                </Button>
              )}
              {CANCELLABLE.includes(o.status) && can(user, PERM.cancelOrder) && (
                <Button variant="danger" onClick={() => setConfirmingCancel(true)} disabled={confirm.busy}>
                  Cancel order
                </Button>
              )}
            </div>
          )}
          {o.status === 'new' && can(user, PERM.confirmOrder) && (
            <p className="muted">Confirming reserves the stock; a made-to-order item gets its lithophane units.</p>
          )}
        </section>
      ) : null}

      {o.status === 'ready' && can(user, PERM.shipOrder) && (
        <ShipCard orderId={o.id} onStale={stale} onShipped={(shipment) => {
          if (can(user, PERM.viewShipments)) navigate(`/shipments/${shipment.id}`)
          else stale()
        }} />
      )}

      <section className="panel" aria-label="Items">
        <h2>Items</h2>
        <Table caption="Items" columns={itemColumns} rows={o.items} rowKey={(i) => i.id} />
      </section>

      <PrintDetails items={o.items} />

      {canViewUnits && (units.loading || units.error || (units.data ?? []).length > 0) && (
        <section className="panel" aria-label="Lithophane units">
          <h2>Lithophane units</h2>
          <ErrorBanner message={units.error ? formErrorMessage(units.error) : null} onRetry={units.reload} />
          {units.loading && !units.data ? (
            <Loading label="Loading lithophane units" />
          ) : units.error ? null : (
            <>
              {planLinks(litho)}
              <Table caption="Lithophane units" columns={unitColumns} rows={units.data ?? []} rowKey={(u) => u.id} />
            </>
          )}
        </section>
      )}

      {canViewHoneycomb && (honeycomb.loading || honeycomb.error || (honeycomb.data ?? []).length > 0) && (
        <section className="panel" aria-label="Honeycomb pieces">
          <h2>Honeycomb pieces</h2>
          <ErrorBanner
            message={honeycomb.error ? formErrorMessage(honeycomb.error) : null}
            onRetry={honeycomb.reload}
          />
          {honeycomb.loading && !honeycomb.data ? (
            <Loading label="Loading honeycomb pieces" />
          ) : honeycomb.error ? null : (
            <>
              {planLinks(pieces)}
              <Table
                caption="Honeycomb pieces"
                columns={honeycombColumns}
                rows={honeycomb.data ?? []}
                rowKey={(u) => u.id}
              />
            </>
          )}
        </section>
      )}

      {o.shipments.length > 0 && (
        <section className="panel" aria-label="Shipments">
          <h2>Shipments</h2>
          <ul className="plain-list">
            {o.shipments.map((s) => (
              <li key={s.id}>
                {can(user, PERM.viewShipments)
                  ? <Link to={`/shipments/${s.id}`}>{s.carrier || 'Carrier'} {s.awb}</Link>
                  : <>{s.carrier || 'Carrier'} {s.awb}</>} · <StatusBadge status={s.status} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </section>
  )
}
