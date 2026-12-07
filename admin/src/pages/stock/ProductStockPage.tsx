import { useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { Movement, Product, StockLot } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatDateTime, formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import { CountForm } from './CountForm'

const MOVES: Record<Movement['movement_type'], string> = {
  batch_in: 'From batch', reserve: 'Reserved', release: 'Released', ship_out: 'Shipped', return_in: 'Returned',
  adjust: 'Adjusted',
}

/** How a movement changes on hand (reserve and release only move units between available and reserved). */
function onHandChange(m: Movement): number {
  if (m.movement_type === 'batch_in' || m.movement_type === 'return_in' || m.movement_type === 'adjust') return m.qty
  if (m.movement_type === 'ship_out') return -m.qty
  return 0
}

/** A lot's ledger, oldest first, with on hand after each row; Adjust for those who may (#350). */
function Ledger({ lot, onChanged }: { lot: StockLot; onChanged: () => void }) {
  const user = useUser()
  const moves = useApiData((signal) => api.get<Movement[]>(`/lots/${lot.id}/movements/`, { signal }), [lot.id, lot.on_hand, lot.reserved])
  const [adjusting, setAdjusting] = useState(false)

  let balance = 0
  const rows = (moves.data ?? []).map((m) => {
    balance += onHandChange(m)
    return { ...m, balance }
  })
  const columns: Column<(typeof rows)[number]>[] = [
    { key: 'when', header: 'When', render: (m) => formatDateTime(m.occurred_at) },
    { key: 'type', header: 'Movement', render: (m) => MOVES[m.movement_type] },
    { key: 'qty', header: 'Qty', align: 'right', render: (m) => (m.movement_type === 'adjust' && m.qty > 0 ? `+${m.qty}` : m.qty) },
    {
      key: 'change',
      header: 'On hand change',
      align: 'right',
      render: (m) => {
        const change = onHandChange(m)
        return change > 0 ? `+${change}` : change < 0 ? `−${-change}` : '—'
      },
    },
    { key: 'balance', header: 'On hand after', align: 'right', render: (m) => m.balance },
    { key: 'order', header: 'Order', render: (m) => (m.order_id ? <Link to={`/orders/${m.order_id}`}>{m.order_no}</Link> : '—') },
    { key: 'reason', header: 'Reason', render: (m) => m.reason || '—' },
    { key: 'who', header: 'By', render: (m) => m.actor_name ?? '—' },
  ]

  return (
    <Panel title={`Ledger of lot ${lot.id}`}>
      {(can(user, PERM.adjustStock) && !adjusting) || can(user, PERM.viewAudit) ? (
        <p className="action-row">
          {can(user, PERM.adjustStock) && !adjusting && (
            <Button variant="secondary" onClick={() => setAdjusting(true)}>Adjust count</Button>
          )}
          {can(user, PERM.viewAudit) && <Link to={`/audit?table=inventory_stocklot&row=${lot.id}`}>Adjustment history</Link>}
        </p>
      ) : null}
      {adjusting && (
        <CountForm
          label={`Adjust lot ${lot.id}`}
          submit="Adjust count"
          signed
          hint={`A correction after a count, e.g. -1 for a broken piece. On hand cannot go below the ${lot.reserved} reserved.`}
          onSubmit={async (qty, reason) => {
            await api.post(`/lots/${lot.id}/adjust/`, { qty, reason })
            setAdjusting(false)
            onChanged()
          }}
          onCancel={() => setAdjusting(false)}
        />
      )}
      <ErrorBanner message={moves.error ? formErrorMessage(moves.error) : null} onRetry={moves.reload} />
      {moves.loading && !moves.data ? (
        <Loading label="Loading the ledger" />
      ) : (
        <Table caption={`Ledger of lot ${lot.id}`} columns={columns} rows={rows} rowKey={(m) => m.id} empty="No movements." />
      )}
    </Panel>
  )
}

/** One product's lots and, for the lot picked (`?lot=`), its ledger (#350). */
export default function ProductStockPage() {
  const { productId } = useParams()
  const [params, setParams] = useSearchParams()
  const user = useUser()
  const lots = useApiData((signal) => api.getAll<StockLot>('/lots/', { query: { product: productId ?? '' }, signal }), [productId])
  const product = useApiData((signal) => api.get<Product>(`/products/${productId}/`, { signal }), [productId])
  const showCost = can(user, PERM.viewCosts)
  const picked = Number(params.get('lot'))

  if (lots.loading && !lots.data) return <Loading label="Loading lots" />
  if (!lots.data) return <ErrorBanner message={formErrorMessage(lots.error)} onRetry={lots.reload} />
  const named = product.data ?? (lots.data[0] ? { sku: lots.data[0].sku, name: lots.data[0].product_name } : null)
  const open = lots.data.find((l) => l.id === picked)

  const columns: Column<StockLot>[] = [
    { key: 'id', header: 'Lot', render: (l) => l.id },
    { key: 'batch', header: 'Batch', render: (l) => (l.batch ? <Link to={`/batches/${l.batch}`}>{l.batch_no}</Link> : '—') },
    { key: 'location', header: 'Location', render: (l) => l.location || '—' },
    { key: 'on_hand', header: 'On hand', align: 'right', render: (l) => l.on_hand },
    { key: 'reserved', header: 'Reserved', align: 'right', render: (l) => l.reserved },
    { key: 'available', header: 'Available', align: 'right', render: (l) => l.available },
    ...(showCost ? [{ key: 'cost', header: 'Cost each', align: 'right' as const, render: (l: StockLot) => formatMoney(l.unit_cost) }] : []),
    { key: 'created', header: 'In stock since', render: (l) => formatDateTime(l.created_at) },
    {
      key: 'ledger',
      header: 'Ledger',
      render: (l) => (
        <button type="button" className="link-button" aria-pressed={l.id === picked}
          onClick={() => setParams(l.id === picked ? {} : { lot: String(l.id) })}>
          {l.id === picked ? 'Hide' : 'Show'}<span className="visually-hidden"> ledger of lot {l.id}</span>
        </button>
      ),
    },
  ]

  return (
    <section>
      <p>
        <Link to="/stock">← Stock</Link>
      </p>
      <PageHeader title={named ? `${named.sku} ${named.name}` : 'Stock'} eyebrow="Stock lots" />
      <Table caption="Lots" columns={columns} rows={lots.data} rowKey={(l) => l.id}
        rowClassName={(l) => (l.on_hand === 0 ? 'row-muted' : undefined)} empty="This product has no stock lots yet." />
      <p className="muted">Each closed batch adds a lot. Orders take from the oldest lot first.</p>
      {open && <Ledger key={open.id} lot={open} onChanged={lots.reload} />}
    </section>
  )
}
