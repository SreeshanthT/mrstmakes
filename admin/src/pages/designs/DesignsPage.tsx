import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { DesignRow, Product } from '../../api/types'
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

/** The shop's ready-made designs (docs/06 "GET, POST /products/designs/"), one tab per product line. */
export default function DesignsPage() {
  const user = useUser()
  const mayAdd = can(user, PERM.addProduct)
  const { data, error, loading } = useApiData((signal) => api.getAll<DesignRow>('/products/designs/', { signal }))
  const [adding, setAdding] = useState(false)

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
    { key: 'home', header: 'Home page', render: (d) => (d.store_featured ? (d.store_sort ? `Trending #${d.store_sort}` : 'Trending') : '—') },
  ]

  return (
    <>
      <PageHeader title="Ready-made designs">
        {mayAdd && !adding && <Button onClick={() => setAdding(true)}>New design</Button>}
      </PageHeader>
      <Tabs label="Product line" tabs={[{ label: 'Lithophane', to: '?kind=lithophane', active: true }]} />
      {adding && <NewDesignForm onCancel={() => setAdding(false)} />}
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
