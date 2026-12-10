import { useCallback, useMemo, useRef, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router'
import Insights from './Insights'
import { api, formErrorMessage } from '../../api/client'
import type {
  Dashboard,
  LowSpool,
  LowStock,
  OrderInProduction,
  Printer,
  PrintingNow,
  Product,
  RejectRate,
  Run,
} from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime, formatDuration, formatGrams, formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { usePolling } from '../../hooks/usePolling'
import { LiveBadge, LiveProgress } from '../printers/live'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table } from '../../ui/Table'

function Card({ title, children, wide = false }: { title: string; children: ReactNode; wide?: boolean }) {
  return (
    <section className={wide ? 'card card-wide' : 'card'} aria-label={title}>
      <h2>{title}</h2>
      {children}
    </section>
  )
}

const ORDER_LABELS: Record<string, string> = {
  new: 'New', confirmed: 'Confirmed', in_production: 'In production', ready: 'Ready to pack', shipped: 'Shipped',
  delivered: 'Delivered', returned: 'Returned', cancelled: 'Cancelled',
}

/** The production home page: what is printing, what to print next, what is running low. */
export default function DashboardPage() {
  const user = useUser()
  const canPlan = can(user, PERM.planBatch)
  const canSeeOrders = can(user, PERM.viewOrders)
  const [params, setParams] = useSearchParams()
  const days = [7, 30, 90].includes(Number(params.get('days'))) ? Number(params.get('days')) : 30
  const full = useApiData((signal) => api.get<Dashboard>('/dashboard/', { query: { days }, signal }), [days])
  // the 10-second poll asks only for what changes by the second (?live=1) and lays it over the full answer
  const [liveData, setLiveData] = useState<{ base: Dashboard; data: Dashboard } | null>(null)
  const [liveBusy, setLiveBusy] = useState(false)
  const busyRef = useRef(false)
  const dash = { ...full, data: full.data && liveData?.base === full.data ? { ...full.data, ...liveData.data } : full.data }
  // only for the low-stock plan links: the dashboard names products by SKU
  const products = useApiData((signal) => api.getAll<Product>('/products/', { signal }))
  const d = dash.data
  const idBySku = useMemo(() => new Map((products.data ?? []).map((p) => [p.sku, p.id])), [products.data])
  // the live state of each printer (printer bridge), by printer code
  const canSeePrinters = can(useUser(), PERM.viewPrinters)
  const printerList = useApiData(
    (signal) => (canSeePrinters ? api.getAll<Printer>('/printers/', { signal }) : Promise.resolve([])),
    [canSeePrinters],
  )
  const byCode = useMemo(() => new Map((printerList.data ?? []).map((p) => [p.code, p])), [printerList.data])
  // runs that wait for a person (unknown names or missing figures), for production roles
  const canSeeRuns = can(useUser(), PERM.viewBatches)
  const waiting = useApiData(
    (signal) =>
      canSeeRuns
        ? api.getAll<Run>('/runs/', { query: { status: 'needs_review' }, signal })
        : Promise.resolve([] as Run[]),
    [canSeeRuns],
  )
  const base = full.data
  const liveReload = useCallback(() => {
    if (base && !busyRef.current) {
      busyRef.current = true
      setLiveBusy(true)
      api.get<Dashboard>('/dashboard/', { query: { live: 1 } })
        .then((data) => setLiveData({ base, data }))
        .catch(() => undefined) // the next poll tries again; Refresh shows an error
        .finally(() => {
          busyRef.current = false
          setLiveBusy(false)
        })
    }
    printerList.reload()
    waiting.reload()
  }, [base, printerList, waiting])
  // only the production sections change by the second; other roles' dashboards are not polled
  const live = !!(dash.data?.printers || dash.data?.printing_now)
  usePolling(liveReload, { enabled: live, busy: full.loading || liveBusy || printerList.loading || waiting.loading })

  function refresh() {
    dash.reload()
    products.reload()
    printerList.reload()
  }

  return (
    <section>
      <PageHeader title="Dashboard">
        <Button variant="secondary" onClick={refresh} busy={dash.loading && !!d}>
          Refresh
        </Button>
      </PageHeader>
      <ErrorBanner message={dash.error ? formErrorMessage(dash.error) : null} onRetry={dash.reload} />
      {dash.loading && !d ? (
        <Loading label="Loading the dashboard" />
      ) : !d ? null : (
        <>
        <Insights d={d} days={days} canPlan={canPlan} onDays={(n) => setParams(n === 30 ? {} : { days: String(n) })} />
        <div className="cards">
          {d.printing_now && (
            <Card title="Printing now" wide>
              <Table<PrintingNow>
                caption="Printing now"
                rows={d.printing_now}
                rowKey={(r) => r.id}
                empty="Nothing is printing."
                columns={[
                  { key: 'batch', header: 'Batch', render: (r) => <Link to={`/batches/${r.id}`}>{r.batch}</Link> },
                  { key: 'printer', header: 'Printer', render: (r) => r.printer },
                  { key: 'product', header: 'Product', render: (r) => r.product },
                  { key: 'qty', header: 'Qty', align: 'right', render: (r) => r.qty },
                  { key: 'live', header: 'Progress', render: (r) => <LiveProgress live={byCode.get(r.printer)?.live} /> },
                  {
                    key: 'since',
                    header: 'Printing for',
                    render: (r) => <span title={formatDateTime(r.started_at)}>{formatDuration(r.started_at)}</span>,
                  },
                ]}
              />
            </Card>
          )}

          {d.orders_in_production && (
            <Card title="Orders in production" wide>
              <Table<OrderInProduction>
                caption="Orders in production"
                rows={d.orders_in_production.orders}
                rowKey={(o) => o.id}
                empty="No made-to-order order is being made."
                columns={[
                  {
                    key: 'order',
                    header: 'Order',
                    render: (o) => (
                      <>
                        {canSeeOrders ? <Link to={`/orders/${o.id}`}>{o.order_no}</Link> : o.order_no}{' '}
                        {o.customer && <span className="muted">{o.customer}</span>}
                      </>
                    ),
                  },
                  {
                    key: 'days',
                    header: 'Waiting',
                    align: 'right',
                    render: (o) => <span title={formatDateTime(o.placed_at)}>{o.days === 1 ? '1 day' : `${o.days} days`}</span>,
                  },
                  {
                    key: 'batches',
                    header: 'Batches',
                    render: (o) => (
                      <ul className="batch-chips">
                        {o.batches.map((b) => (
                          <li key={b.id}>
                            <Link to={`/batches/${b.id}`}>{b.batch_no}</Link> <span className="muted">{b.product} × {b.units}</span>{' '}
                            <StatusBadge status={b.status} />
                            {b.status === 'planned' && !b.has_printer && <span className="badge badge-low">no printer</span>}
                          </li>
                        ))}
                        {o.not_in_batch > 0 && (
                          <li>
                            {canSeeOrders ? (
                              <Link className="badge badge-low" to={`/orders/${o.id}`}>
                                {o.not_in_batch} not in a batch
                              </Link>
                            ) : (
                              <span className="badge badge-low">{o.not_in_batch} not in a batch</span>
                            )}
                          </li>
                        )}
                        {o.preparing > 0 && <li className="muted">{o.preparing} being prepared</li>}
                        {o.batches.length === 0 && o.not_in_batch === 0 && o.preparing === 0 && <li className="muted">—</li>}
                      </ul>
                    ),
                  },
                ]}
              />
              {d.orders_in_production.count > d.orders_in_production.orders.length && (
                <p className="muted">
                  The {d.orders_in_production.orders.length} oldest of {d.orders_in_production.count}.
                </p>
              )}
            </Card>
          )}

          {d.printers && (
            <Card title="Printers">
              {d.printers.length === 0 ? (
                <p className="muted">No active printers.</p>
              ) : (
                <ul className="plain-list">
                  {d.printers.map((p) => (
                    <li key={p.printer}>
                      <strong>{p.printer}</strong> <StatusBadge status={p.status} />{' '}
                      {byCode.get(p.printer) && <LiveBadge printer={byCode.get(p.printer)!} />}
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          )}

          {d.ledger !== undefined && (
            <Card title="Stock ledger check">
              {d.ledger === null ? (
                <p className="muted">The nightly check has not run yet.</p>
              ) : d.ledger.mismatch ? (
                // a standing state, not an event: highlighted, but not an interrupting alert
                <p className="alert-text">
                  Mismatch: {d.ledger.count} {d.ledger.count === 1 ? 'lot does' : 'lots do'} not match the ledger.
                  Checked {formatDateTime(d.ledger.at)}.
                </p>
              ) : (
                <p>All lots match the ledger. Checked {formatDateTime(d.ledger.at)}.</p>
              )}
            </Card>
          )}

          {d.low_stock && (
            <Card title="Low stock: print next" wide>
              {!!products.error && (
                <p className="muted">
                  Plan links are missing: products could not be loaded.{' '}
                  <button type="button" className="link-button" onClick={products.reload}>
                    Try again
                  </button>
                </p>
              )}
              <Table<LowStock>
                caption="Low stock"
                rows={d.low_stock}
                rowKey={(r) => r.product}
                empty="No product is below its reorder level."
                columns={[
                  { key: 'product', header: 'Product', render: (r) => `${r.product} ${r.name}` },
                  { key: 'available', header: 'Available', align: 'right', render: (r) => r.available },
                  { key: 'level', header: 'Reorder level', align: 'right', render: (r) => r.reorder_level },
                  { key: 'more', header: 'Print', align: 'right', render: (r) => <strong>{r.print_more} more</strong> },
                  ...(d.low_stock.some((r) => 'unit_cost' in r)
                    ? [{ key: 'cost', header: 'Unit cost', align: 'right' as const, render: (r: LowStock) => formatMoney(r.unit_cost) }]
                    : []),
                  {
                    key: 'plan',
                    header: '',
                    render: (r) => {
                      const id = idBySku.get(r.product)
                      return canPlan && id ? (
                        <Link to={`/batches/new?product=${id}`}>
                          Plan batch<span className="visually-hidden"> of {r.product}</span>
                        </Link>
                      ) : null
                    },
                  },
                ]}
              />
            </Card>
          )}

          {canSeeRuns && !!waiting.error && (
            <Card title="Runs waiting for a person">
              <ErrorBanner message={formErrorMessage(waiting.error)} onRetry={waiting.reload} />
            </Card>
          )}
          {canSeeRuns && (waiting.data ?? []).length > 0 && (
            <Card title="Runs waiting for a person">
              <ul className="plain-list">
                {(waiting.data ?? []).map((r) => (
                  <li key={r.id}>
                    <Link to={`/batches/${r.batch}`}>Run {r.id}</Link>{' '}
                    <span className="badge badge-needs_review">needs review</span>{' '}
                    <span className="muted">
                      {(r.printer_report as { unknown_objects?: string[] }).unknown_objects?.length
                        ? 'unknown object names'
                        : 'figures to confirm'}
                    </span>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {d.low_spools && (
            <Card title="Low spools">
              {d.low_spools.length === 0 ? (
                <p className="muted">No spool is running low.</p>
              ) : (
                <ul className="plain-list">
                  {d.low_spools.map((s: LowSpool) => (
                    <li key={s.spool}>
                      #{s.spool} {s.material} {s.colour}: <strong>{formatGrams(s.grams_left)}</strong> left
                    </li>
                  ))}
                </ul>
              )}
              <Link to="/spools">All spools</Link>
            </Card>
          )}

          {d.reject_rate && (
            <Card title="Rejects, last 30 days">
              <Table<RejectRate>
                caption="Reject rate per printer"
                rows={d.reject_rate}
                rowKey={(r) => r.printer}
                empty="No QC'd batches in the last 30 days."
                columns={[
                  { key: 'printer', header: 'Printer', render: (r) => r.printer },
                  { key: 'batches', header: 'Batches', align: 'right', render: (r) => r.batches },
                  { key: 'good', header: 'Good', align: 'right', render: (r) => r.good },
                  { key: 'rejected', header: 'Rejected', align: 'right', render: (r) => r.rejected },
                  { key: 'pct', header: 'Reject %', align: 'right', render: (r) => `${r.reject_pct}%` },
                ]}
              />
            </Card>
          )}

          {d.orders_by_status && (
            <Card title="Orders">
              {d.ready_to_pack !== undefined && (
                <p>
                  <span className="big-number">{d.ready_to_pack}</span> <Link to="/orders?status=ready">ready to pack</Link>
                </p>
              )}
              <dl className="facts facts-compact">
                {Object.entries(d.orders_by_status).map(([status, n]) => (
                  <div key={status}>
                    <dt>{ORDER_LABELS[status] ?? status}</dt>
                    <dd>{n}</dd>
                  </div>
                ))}
              </dl>
            </Card>
          )}

          {d.stock_value !== undefined && (
            <Card title="Stock value">
              <p className="big-number">{formatMoney(d.stock_value)}</p>
              <p className="muted">On-hand units at their cost per good unit.</p>
            </Card>
          )}
        </div>
        </>
      )}
    </section>
  )
}
