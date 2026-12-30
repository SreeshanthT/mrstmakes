import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { LithophaneSize, Product, SlicerProfile } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import SizeForm from './SizeForm'

type Editing = { mode: 'add' } | { mode: 'edit'; size: LithophaneSize } | null

interface SizesData {
  sizes: LithophaneSize[]
  /** unit-tracked lithophane products (inactive ones too, so a size's current product can still be shown) */
  products: Product[]
  /** print profiles for the size's own process and filament choice; null without the right to see them */
  profiles: SlicerProfile[] | null
}

/** "150.0" -> "150": sizes read better without a trailing .0 */
const mm = (value: string) => String(Number(value))

export default function LithophaneSizesPage() {
  const user = useUser()
  const mayAdd = can(user, PERM.addSize)
  const mayChange = can(user, PERM.changeSize)
  const mayViewProfiles = can(user, PERM.viewProfiles)
  const { data, error, loading, reload } = useApiData(async (signal): Promise<SizesData> => {
    const sizes = api.getAll<LithophaneSize>('/lithophane-sizes/', { signal })
    // only someone who can add or change a size needs the product list
    const products = mayAdd || mayChange ? api.getAll<Product>('/products/', { signal }) : Promise.resolve([])
    // the profile pickers are a bonus: if the profiles fail to load, the sizes still show (without pickers)
    const profiles: Promise<SlicerProfile[] | null> = (mayAdd || mayChange) && mayViewProfiles
      ? api.get<SlicerProfile[]>('/slicer-profiles/', { signal }).catch((err: unknown) => {
          if (err instanceof DOMException && err.name === 'AbortError') throw err
          return null
        })
      : Promise.resolve(null)
    const [s, p, pr] = await Promise.all([sizes, products, profiles])
    return {
      sizes: s,
      products: p.filter((x) => x.category === 'lithophane' && x.tracking_level === 'unit'),
      profiles: pr,
    }
  })
  const [editing, setEditing] = useState<Editing>(null)

  const allColumns: Column<LithophaneSize>[] = [
    {
      key: 'name',
      header: 'Size',
      render: (s) => (
        <>
          {s.name}
          {!s.active && <span className="badge">Inactive</span>}
          {s.active && s.on_sale === false && <span className="badge">Researching</span>}
        </>
      ),
    },
    { key: 'dims', header: 'Width × height', render: (s) => `${mm(s.width_mm)} × ${mm(s.height_mm)} mm` },
    { key: 'orientation', header: 'Shape', render: (s) => s.orientation },
    { key: 'thickness', header: 'Thickness', render: (s) => `${mm(s.min_thickness_mm)}–${mm(s.max_thickness_mm)} mm` },
    { key: 'border', header: 'Border', render: (s) => `${mm(s.border_mm)} mm` },
    {
      key: 'addon',
      header: 'Add-on',
      render: (s) => s.addon_name || '—',
    },
    {
      key: 'parts',
      header: 'Parts cost',
      align: 'right',
      // the bill of materials' bought parts (#318); the API sends it only with core.view_costs
      render: (s) => (s.components_cost == null ? '—' : formatMoney(s.components_cost)),
    },
    { key: 'product', header: 'Product', render: (s) => s.product_sku },
    { key: 'order', header: 'Order', align: 'right', render: (s) => s.sort_order },
  ]
  // the parts cost is a cost figure: only with core.view_costs (#318)
  const columns = allColumns.filter((c) => c.key !== 'parts' || can(user, PERM.viewCosts))
  if (mayChange) columns.push({
    key: 'edit',
    header: '',
    render: (s) => (
      <button type="button" className="link-button" onClick={() => setEditing({ mode: 'edit', size: s })}>
        Edit<span className="visually-hidden"> size {s.name}</span>
      </button>
    ),
  })

  function saved() {
    setEditing(null)
    reload()
  }

  return (
    <section>
      <PageHeader title="Lithophane sizes">
        {!editing && mayAdd && <Button onClick={() => setEditing({ mode: 'add' })}>Add size</Button>}
      </PageHeader>
      <p className="muted">The flat sizes the store offers, in the order shown. A size is never deleted: make it inactive.</p>
      {editing && data && (
        <SizeForm
          key={editing.mode === 'edit' ? editing.size.id : 'new'}
          size={editing.mode === 'edit' ? editing.size : undefined}
          products={data.products}
          profiles={data.profiles ?? undefined}
          onSaved={saved}
          onBomChanged={reload}
          onCancel={() => setEditing(null)}
        />
      )}
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      {loading && !data ? (
        <Loading label="Loading sizes" />
      ) : (
        <Table
          caption="Lithophane sizes"
          columns={columns}
          rows={data?.sizes ?? []}
          rowKey={(s) => s.id}
          empty="No sizes yet."
          rowClassName={(s) => (s.active ? undefined : 'row-muted')}
        />
      )}
    </section>
  )
}
