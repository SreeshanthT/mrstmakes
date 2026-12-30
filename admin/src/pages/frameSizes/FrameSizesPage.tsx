import { useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { FrameSize, FrameStyle, Product, SlicerProfile } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import FrameDrawing from './FrameDrawing'
import FrameSizeForm from './FrameSizeForm'
import { SHAPES, STYLES } from './shapes'

type Editing = { mode: 'add' } | { mode: 'edit'; size: FrameSize } | { mode: 'copy'; size: FrameSize } | null

const styleLabel = (style: FrameStyle) => STYLES.find((s) => s.value === style)?.label ?? style

interface FramesData {
  sizes: FrameSize[]
  /** unit-tracked honeycomb products (inactive ones too, so a size's current product can still be shown) */
  products: Product[]
  /** batch-tracked accessories: the desk stands (#336) */
  accessories: Product[]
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
      accessories: p.filter((x) => x.category === 'accessory' && x.tracking_level === 'batch'),
      profiles: pr,
    }
  })
  const [editing, setEditing] = useState<Editing>(null)
  const [only, setOnly] = useState<FrameStyle | ''>('')
  /** bill-of-materials lines a copy left out (an inactive component, a part waiting for its file) */
  const [leftOut, setLeftOut] = useState<string[]>([])

  const allColumns: Column<FrameSize>[] = [
    {
      key: 'name',
      header: 'Frame',
      render: (s) => (
        <>
          {s.name}
          {!s.active && <span className="badge">Inactive</span>}
          {s.active && s.on_sale === false && <span className="badge">Researching</span>}
        </>
      ),
    },
    { key: 'style', header: 'Product', render: (s) => styleLabel(s.style) },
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
          <>
            <div className="frame-drawings">
              {s.orientations.map((o) => (
                <FrameDrawing key={o.orient} orientation={o} name={s.name} />
              ))}
            </div>
            {s.active && s.offer_problem && <span className="field-error">Not offered: {s.offer_problem}</span>}
          </>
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
  if (mayChange || mayAdd) columns.push({
    key: 'edit',
    header: '',
    render: (s) => (
      <span className="row-actions">
        {mayChange && (
          <button type="button" className="link-button" onClick={() => setEditing({ mode: 'edit', size: s })}>
            Edit<span className="visually-hidden"> frame {s.name} ({styleLabel(s.style)})</span>
          </button>
        )}
        {mayAdd && (
          <button type="button" className="link-button" onClick={() => setEditing({ mode: 'copy', size: s })}>
            Copy<span className="visually-hidden"> frame {s.name} ({styleLabel(s.style)})</span>
          </button>
        )}
      </span>
    ),
  })
  const rows = (data?.sizes ?? []).filter((s) => !only || s.style === only)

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
        The frames of each honeycomb product (Honeycomb, Black &amp; white, Line art), in the order shown. A frame's
        desk stands are stocked products of their own, offered with any piece. Each piece is priced from its own slice; a size is never deleted: make it inactive.
      </p>
      <div className="filters">
        <Field label="Show">
          <select value={only} onChange={(e) => setOnly(e.target.value as FrameStyle | '')}>
            <option value="">Every product</option>
            {STYLES.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {editing?.mode === 'copy' && (
        <CopyFrame
          size={editing.size}
          onCopied={(copy) => {
            reload()
            setLeftOut(copy.skipped_bom_lines ?? [])
            setEditing(mayChange ? { mode: 'edit', size: copy } : null)
          }}
          onCancel={() => setEditing(null)}
        />
      )}
      {leftOut.length > 0 && (
        <p className="muted" role="status">
          Copied without: {leftOut.join(', ')}. Add them on the copy if it needs them.
        </p>
      )}
      {editing && editing.mode !== 'copy' && data && (
        <FrameSizeForm
          key={editing.mode === 'edit' ? editing.size.id : 'new'}
          size={editing.mode === 'edit' ? editing.size : undefined}
          products={data.products}
          accessories={data.accessories}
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
          rows={rows}
          rowKey={(s) => s.id}
          empty="No frame sizes yet."
          rowClassName={(s) => (s.active ? undefined : 'row-muted')}
        />
      )}
    </section>
  )
}

/** A new frame for another honeycomb product with this one's values and bill of materials (#327). */
function CopyFrame({ size, onCopied, onCancel }: {
  size: FrameSize
  onCopied: (copy: FrameSize & { skipped_bom_lines?: string[] }) => void
  onCancel: () => void
}) {
  const others = STYLES.filter((s) => s.value !== size.style)
  const [style, setStyle] = useState<FrameStyle>(others[0].value)
  const [name, setName] = useState(size.name)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onCopied(await api.post<FrameSize & { skipped_bom_lines?: string[] }>(`/honeycomb/frame-sizes/${size.id}/copy/`,
        { style, name: name.trim() }))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title={`Copy frame ${size.name}`}>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, ['style', 'name'])} />
        <p className="muted">
          A new frame with the same sizes, product, profiles and bill of materials, for another honeycomb product.
        </p>
        <div className="form-grid">
          <Field label="For" errors={fieldErrors(error, 'style')}>
            <select value={style} onChange={(e) => setStyle(e.target.value as FrameStyle)}>
              {others.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Name" errors={fieldErrors(error, 'name')}>
            <input value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
        </div>
        <div className="form-actions">
          <Button type="submit" busy={busy}>Copy frame</Button>
          <Button variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
        </div>
      </form>
    </Panel>
  )
}
