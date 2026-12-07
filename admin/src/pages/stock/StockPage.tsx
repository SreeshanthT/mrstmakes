import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { api, formErrorMessage } from '../../api/client'
import type { PartLot, StockRow } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import { Tabs } from '../../ui/Tabs'
import { CountForm } from './CountForm'

/** Every batch-tracked product's stock (GET /stock/), with a search and a low-only filter (#350). */
function ProductsTab() {
  const user = useUser()
  const stock = useApiData((signal) => api.get<StockRow[]>('/stock/', { signal }))
  const [search, setSearch] = useState('')
  const [lowOnly, setLowOnly] = useState(false)
  const showValue = can(user, PERM.viewCosts)
  if (stock.loading && !stock.data) return <Loading label="Loading stock" />
  if (!stock.data) return <ErrorBanner message={formErrorMessage(stock.error)} onRetry={stock.reload} />

  const words = search.trim().toLowerCase()
  const tracked = stock.data.filter((r) => r.tracking_level === 'batch')
  const rows = tracked.filter((r) => (!lowOnly || r.low)
    && (!words || r.sku.toLowerCase().includes(words) || r.name.toLowerCase().includes(words)))
  // in paise, so many rows add up exactly
  const total = tracked.reduce((sum, r) => sum + Math.round(Number(r.value ?? 0) * 100), 0) / 100

  const columns: Column<StockRow>[] = [
    { key: 'sku', header: 'SKU', render: (r) => <Link to={`/stock/${r.product}`}>{r.sku}</Link> },
    { key: 'name', header: 'Product', render: (r) => r.name },
    { key: 'on_hand', header: 'On hand', align: 'right', render: (r) => r.on_hand },
    { key: 'reserved', header: 'Reserved', align: 'right', render: (r) => r.reserved },
    {
      key: 'available',
      header: 'Available',
      align: 'right',
      render: (r) => (
        <>
          {r.low && <span className="badge badge-low">Low</span>} {r.available}
          {r.reorder_level > 0 && <span className="muted"> / {r.reorder_level}</span>}
        </>
      ),
    },
    { key: 'lots', header: 'Lots', align: 'right', render: (r) => r.lots },
    ...(showValue ? [{ key: 'value', header: 'Value', align: 'right' as const, render: (r: StockRow) => formatMoney(r.value) }] : []),
  ]

  return (
    <>
      <div className="filters">
        <label>
          Search
          <input type="search" value={search} placeholder="SKU or name" onChange={(e) => setSearch(e.target.value)} />
        </label>
        <label>
          <input type="checkbox" checked={lowOnly} onChange={(e) => setLowOnly(e.target.checked)} /> Low stock only
        </label>
      </div>
      <Table caption="Stock per product" columns={columns} rows={rows} rowKey={(r) => r.product}
        rowClassName={(r) => (r.low ? 'row-low' : undefined)}
        empty={tracked.length === 0 ? 'No stocked products yet.' : 'No product matches.'} />
      <p className="muted">
        Available is on hand minus what open orders reserved; the number after it is the reorder level.
        {showValue && <> Stock value at cost: <strong>{formatMoney(total)}</strong>.</>}
      </p>
    </>
  )
}

/** Every part lot with parts on hand, across products, with Scrap and Adjust (#350). */
function PartsTab() {
  const user = useUser()
  const lots = useApiData((signal) => api.getAll<PartLot>('/part-stock/', { query: { in_stock: 'true' }, signal }))
  const [acting, setActing] = useState<{ id: number; kind: 'scrap' | 'adjust' } | null>(null)
  const canChange = can(user, PERM.adjustPartStock)
  const showCost = can(user, PERM.viewCosts)
  if (lots.loading && !lots.data) return <Loading label="Loading parts stock" />
  if (!lots.data) return <ErrorBanner message={formErrorMessage(lots.error)} onRetry={lots.reload} />

  async function send(lot: PartLot, kind: 'scrap' | 'adjust', qty: number, reason: string) {
    await api.post(`/part-stock/${lot.id}/${kind}/`, { qty, reason })
    setActing(null)
    lots.reload()
  }

  const columns: Column<PartLot>[] = [
    { key: 'product', header: 'Product', render: (l) => l.sku },
    { key: 'part', header: 'Part', render: (l) => l.part_name },
    { key: 'batch', header: 'From batch', render: (l) => (l.batch ? <Link to={`/batches/${l.batch}`}>{l.batch_no}</Link> : '—') },
    { key: 'on_hand', header: 'On hand', align: 'right', render: (l) => l.on_hand },
    ...(showCost ? [{ key: 'cost', header: 'Cost each', align: 'right' as const, render: (l: PartLot) => formatMoney(l.unit_cost) }] : []),
    ...(canChange
      ? [{
          key: 'actions',
          header: 'Actions',
          render: (l: PartLot) => (
            <span className="action-row">
              <button type="button" className="link-button" onClick={() => setActing({ id: l.id, kind: 'scrap' })}>
                Scrap<span className="visually-hidden"> {l.part_name} lot {l.id}</span>
              </button>
              <button type="button" className="link-button" onClick={() => setActing({ id: l.id, kind: 'adjust' })}>
                Adjust<span className="visually-hidden"> {l.part_name} lot {l.id}</span>
              </button>
            </span>
          ),
        }]
      : []),
  ]
  const open = acting && lots.data.find((l) => l.id === acting.id)

  return (
    <>
      {open && acting && (
        <CountForm
          key={`${acting.kind}-${open.id}`}
          label={`${acting.kind === 'scrap' ? 'Scrap' : 'Adjust'} ${open.part_name} lot ${open.id}`}
          submit={acting.kind === 'scrap' ? 'Scrap parts' : 'Adjust count'}
          signed={acting.kind === 'adjust'}
          hint={acting.kind === 'scrap' ? 'Scrapped parts count as waste on the day.' : 'A correction after a count; it is kept in the ledger.'}
          onSubmit={(qty, reason) => send(open, acting.kind, qty, reason)}
          onCancel={() => setActing(null)}
        />
      )}
      <Table caption="Parts stock" columns={columns} rows={lots.data} rowKey={(l) => l.id} empty="No leftover parts." />
      <p className="muted">Good parts left over from closed batches, used first by the next batch of the product.</p>
    </>
  )
}

/** Inventory → Stock: products in stock and leftover parts, one tab each by permission (#350). */
export default function StockPage() {
  const user = useUser()
  const [params] = useSearchParams()
  const tabs = [
    ...(can(user, PERM.viewStock) ? [{ key: 'products', label: 'Products' }] : []),
    ...(can(user, PERM.viewPartStock) ? [{ key: 'parts', label: 'Parts' }] : []),
  ]
  const asked = params.get('tab')
  const tab = tabs.find((t) => t.key === asked)?.key ?? tabs[0]?.key
  return (
    <>
      <PageHeader title="Stock" eyebrow="Inventory" />
      {tabs.length > 1 && <Tabs label="Stock" tabs={tabs.map((t) => ({ label: t.label, to: `?tab=${t.key}`, active: t.key === tab }))} />}
      {tab === 'products' ? <ProductsTab /> : <PartsTab />}
    </>
  )
}
