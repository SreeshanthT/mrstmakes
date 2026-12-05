import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { FrameSize, Product, SlicerProfile } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import FrameDrawing from './FrameDrawing'
import FrameSizeForm from './FrameSizeForm'
import { SHAPES } from './shapes'

type Editing = { mode: 'add' } | { mode: 'edit'; size: FrameSize } | null

interface FramesData {
  sizes: FrameSize[]
  /** unit-tracked honeycomb products (inactive ones too, so a size's current product can still be shown) */
  products: Product[]
  /** print profiles for the size's own process and filament choice; null without the right to see them */
  profiles: SlicerProfile[] | null
}

/** "228.0" -> "228" */
const mm = (value: string) => String(Number(value))

/** The honeycomb wall-art frames the store offers (docs/honeycomb.md "Frame sizes"). */
export default function FrameSizesPage() {
  const user = useUser()
  const mayAdd = can(user, PERM.addFrameSize)
  const mayChange = can(user, PERM.changeFrameSize)
  const mayViewProfiles = can(user, PERM.viewProfiles)
  const { data, error, loading, reload } = useApiData(async (signal): Promise<FramesData> => {
    const sizes = api.getAll<FrameSize>('/honeycomb/frame-sizes/', { signal })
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
      products: p.filter((x) => x.category === 'honeycomb' && x.tracking_level === 'unit'),
      profiles: pr,
    }
  })
  const [editing, setEditing] = useState<Editing>(null)

  const allColumns: Column<FrameSize>[] = [
    {
      key: 'name',
      header: 'Frame',
      render: (s) => (
        <>
          {s.name}
          {!s.active && <span className="badge">Inactive</span>}
        </>
      ),
    },
    { key: 'shape', header: 'Shape', render: (s) => SHAPES.find((x) => x.value === s.shape)?.label ?? s.shape },
    { key: 'art', header: 'Picture', render: (s) => `${mm(s.art_width_mm)} × ${mm(s.art_height_mm)} mm` },
    { key: 'frame', header: 'Frame width', render: (s) => `${mm(s.frame_width_mm)} mm` },
    {
      key: 'drawings',
      header: 'Printed',
      render: (s) =>
        s.problem ? (
          <span className="field-error">Cannot print: {s.problem}</span>
        ) : (
          <div className="frame-drawings">
            {s.orientations.map((o) => (
              <FrameDrawing key={o.orient} orientation={o} name={s.name} />
            ))}
          </div>
        ),
    },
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
        Edit<span className="visually-hidden"> frame {s.name}</span>
      </button>
    ),
  })

  function saved() {
    setEditing(null)
    reload()
  }

  return (
    <section>
      <PageHeader title="Frame sizes">
        {!editing && mayAdd && <Button onClick={() => setEditing({ mode: 'add' })}>Add frame size</Button>}
      </PageHeader>
      <p className="muted">
        The honeycomb wall-art frames the store offers, in the order shown. Each piece is priced from its own slice;
        a size is never deleted: make it inactive.
      </p>
      {editing && data && (
        <FrameSizeForm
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
        <Loading label="Loading frame sizes" />
      ) : (
        <Table
          caption="Frame sizes"
          columns={columns}
          rows={data?.sizes ?? []}
          rowKey={(s) => s.id}
          empty="No frame sizes yet."
          rowClassName={(s) => (s.active ? undefined : 'row-muted')}
        />
      )}
    </section>
  )
}
