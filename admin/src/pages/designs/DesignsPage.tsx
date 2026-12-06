import { useState, type FormEvent } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { DesignRow, HoneycombDesign, Product } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'
import { StatusBadge } from '../../ui/StatusBadge'
import { Table, type Column } from '../../ui/Table'
import { Tabs } from '../../ui/Tabs'

/** A new design by name; the API makes the lithophane product behind it. Opens the new design when made. */
function NewDesignForm({ onCancel }: { onCancel: () => void }) {
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const made = await api.post<Product>('/products/designs/', { name: name.trim(), store_description: description.trim() })
      navigate(`/designs/lithophane/${made.id}`)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title="New lithophane design">
      <form onSubmit={(e) => void submit(e)} noValidate>
        <ErrorBanner message={formErrorMessage(error, ['name', 'store_description'])} />
        <div className="form-grid">
          <Field label="Name" errors={fieldErrors(error, 'name')} hint="Shown in the store, e.g. “Starry night”.">
            <input value={name} maxLength={160} required onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Store description" errors={fieldErrors(error, 'store_description')}
            hint="Optional: the line under the design in the store.">
            <textarea value={description} maxLength={1000} rows={2} onChange={(e) => setDescription(e.target.value)} />
          </Field>
        </div>
        <p className="muted">Next you add the artwork, slice it at every size and put it on sale.</p>
        <div className="form-actions">
          <Button type="submit" busy={busy} disabled={!name.trim()}>Create design</Button>
          <Button type="button" variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
        </div>
      </form>
    </Panel>
  )
}

/** A new honeycomb design: name, description and orientation; the artwork comes next on its page. */
function NewHoneycombForm({ onCancel }: { onCancel: () => void }) {
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')
  const [orient, setOrient] = useState<'portrait' | 'landscape'>('portrait')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const made = await api.post<HoneycombDesign>('/honeycomb/designs/',
        { name: name.trim(), description: description.trim(), orient })
      navigate(`/designs/honeycomb/${made.id}`)
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title="New honeycomb design">
      <form onSubmit={(e) => void submit(e)} noValidate>
        <ErrorBanner message={formErrorMessage(error, ['name', 'description', 'orient'])} />
        <div className="form-grid">
          <Field label="Name" errors={fieldErrors(error, 'name')} hint="Shown in the store, e.g. “Lotus”.">
            <input value={name} maxLength={120} required onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Description" errors={fieldErrors(error, 'description')} hint="Optional: the line under it in the store.">
            <textarea value={description} maxLength={1000} rows={2} onChange={(e) => setDescription(e.target.value)} />
          </Field>
          <Field label="Orientation" errors={fieldErrors(error, 'orient')}>
            <select value={orient} onChange={(e) => setOrient(e.target.value as 'portrait' | 'landscape')}>
              <option value="portrait">Portrait</option>
              <option value="landscape">Landscape</option>
            </select>
          </Field>
        </div>
        <p className="muted">Next you upload the artwork; it is prepared and priced in every frame by itself.</p>
        <div className="form-actions">
          <Button type="submit" busy={busy} disabled={!name.trim()}>Create design</Button>
          <Button type="button" variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
        </div>
      </form>
    </Panel>
  )
}

const homeLabel = (featured: boolean | undefined, sort: number | undefined) =>
  featured ? (sort ? `Trending #${sort}` : 'Trending') : '—'

function LithophaneList() {
  const { data, error, loading } = useApiData((signal) => api.getAll<DesignRow>('/products/designs/', { signal }))
  const columns: Column<DesignRow>[] = [
    {
      key: 'art', header: 'Artwork',
      render: (d) => (d.design_image_url
        ? <img className="design-thumb" src={d.design_image_url} alt="" />
        : <span className="muted">None yet</span>),
    },
    {
      key: 'name', header: 'Design',
      render: (d) => (
        <>
          <Link to={`/designs/lithophane/${d.id}`}>{d.name}</Link>
          {!d.active && <span className="badge">Inactive</span>}
        </>
      ),
    },
    { key: 'sizes', header: 'Sizes ready', align: 'right', render: (d) => d.ready_sizes },
    { key: 'from', header: 'From', align: 'right', render: (d) => (d.from_price ? formatMoney(d.from_price) : '—') },
    { key: 'sale', header: 'In the store', render: (d) => (d.store_published ? 'On sale' : 'Hidden') },
    { key: 'home', header: 'Home page', render: (d) => homeLabel(d.store_featured, d.store_sort) },
  ]
  return (
    <>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      {loading && !data ? (
        <Loading />
      ) : (
        <Table caption="Lithophane designs" columns={columns} rows={data ?? []} rowKey={(d) => d.id}
          empty="No designs yet. Create one to sell your own artwork as a lithophane." />
      )}
    </>
  )
}

function HoneycombList() {
  const { data, error, loading } = useApiData((signal) => api.getAll<HoneycombDesign>('/honeycomb/designs/', { signal }))
  const columns: Column<HoneycombDesign>[] = [
    {
      key: 'art', header: 'Artwork',
      render: (d) => (d.art_url ? <img className="design-thumb" src={d.art_url} alt="" /> : <span className="muted">None yet</span>),
    },
    {
      key: 'name', header: 'Design',
      render: (d) => (
        <>
          <Link to={`/designs/honeycomb/${d.id}`}>{d.name}</Link>
          {!d.active && <span className="badge">Inactive</span>}
        </>
      ),
    },
    { key: 'status', header: 'Status', render: (d) => <StatusBadge status={d.status} /> },
    { key: 'orient', header: 'Orientation', render: (d) => (d.orient === 'portrait' ? 'Portrait' : 'Landscape') },
    { key: 'style', header: 'Style', render: (d) => (d.settings?.style === 'line' ? 'Line art'
      : d.settings?.style === 'duo' ? 'Black & white' : 'Honeycomb (desk stand)') },
    { key: 'sale', header: 'In the store', render: (d) => (d.published ? 'On sale' : 'Hidden') },
    { key: 'home', header: 'Home page', render: (d) => homeLabel(d.featured, d.sort) },
  ]
  return (
    <>
      <ErrorBanner message={error ? formErrorMessage(error) : null} />
      {loading && !data ? (
        <Loading />
      ) : (
        <Table caption="Honeycomb designs" columns={columns} rows={data ?? []} rowKey={(d) => d.id}
          empty="No designs yet. Create one to sell your own artwork as honeycomb wall art." />
      )}
    </>
  )
}

type Kind = 'lithophane' | 'honeycomb'

/** The shop's ready-made designs (docs/06 "/products/designs/", "/honeycomb/designs/"), one tab per product line
 * the user may see; `?kind=` picks the tab, so each has its own link. */
export default function DesignsPage() {
  const user = useUser()
  const [params] = useSearchParams()
  const [adding, setAdding] = useState<Kind | null>(null)
  const kinds: Kind[] = [
    ...(can(user, PERM.viewProducts) ? ['lithophane' as const] : []),
    ...(can(user, PERM.viewHoneycombDesigns) ? ['honeycomb' as const] : []),
  ]
  const asked = params.get('kind') as Kind | null
  const kind: Kind = asked && kinds.includes(asked) ? asked : kinds[0]
  const mayAdd = kind === 'lithophane' ? can(user, PERM.addProduct) : can(user, PERM.addHoneycombDesign)

  return (
    <>
      <PageHeader title="Ready-made designs">
        {mayAdd && adding !== kind && <Button onClick={() => setAdding(kind)}>New design</Button>}
      </PageHeader>
      <Tabs label="Product line" tabs={kinds.map((k) => ({
        label: k === 'lithophane' ? 'Lithophane' : 'Honeycomb', to: `?kind=${k}`, active: k === kind,
      }))} />
      {adding === kind && (kind === 'lithophane'
        ? <NewDesignForm onCancel={() => setAdding(null)} />
        : <NewHoneycombForm onCancel={() => setAdding(null)} />)}
      {kind === 'lithophane' ? <LithophaneList /> : <HoneycombList />}
    </>
  )
}
