import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Product } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'

export const CATEGORIES = ['brain-toy', 'decor', 'gadget', 'toy', 'lithophane'] as const

function AddProduct({ onSaved, onCancel }: { onSaved: (p: Product) => void; onCancel: () => void }) {
  const [values, setValues] = useState({ sku: '', name: '', category: 'toy', tracking_level: 'batch' })
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const set = (name: keyof typeof values) => (e: { target: { value: string } }) =>
    setValues((v) => ({ ...v, [name]: e.target.value }))

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      onSaved(await api.post<Product>('/products/', { ...values, sku: values.sku.trim(), name: values.name.trim() }))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title="Add product">
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, ['sku', 'name', 'category', 'tracking_level'])} />
        <div className="form-grid">
          <Field label="SKU" errors={fieldErrors(error, 'sku')} hint="A short code, e.g. DINO-01">
            <input value={values.sku} onChange={set('sku')} required />
          </Field>
          <Field label="Name" errors={fieldErrors(error, 'name')}>
            <input value={values.name} onChange={set('name')} required />
          </Field>
          <Field label="Category" errors={fieldErrors(error, 'category')}>
            <select
              value={values.category}
              onChange={(e) =>
                // a lithophane is made to order: tracked per unit
                setValues((v) => ({ ...v, category: e.target.value, ...(e.target.value === 'lithophane' ? { tracking_level: 'unit' } : {}) }))
              }
            >
              {CATEGORIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </Field>
          <Field
            label="Tracking"
            errors={fieldErrors(error, 'tracking_level')}
            hint="Made to order (lithophane) is tracked per unit and has no parts."
          >
            <select value={values.tracking_level} onChange={set('tracking_level')}>
              <option value="batch">In batches</option>
              <option value="unit">Per unit (made to order)</option>
            </select>
          </Field>
        </div>
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            Save product
          </Button>
          <Button variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}

/** Products and, on each product's page, the parts it is printed in (docs/04 "Products and parts"). */
export default function ProductsPage() {
  const user = useUser()
  const { data, error, loading, reload } = useApiData((signal) => api.getAll<Product>('/products/', { signal }))
  const [adding, setAdding] = useState(false)

  const columns: Column<Product>[] = [
    { key: 'sku', header: 'SKU', render: (p) => <Link to={`/products/${p.id}`}>{p.sku}</Link> },
    { key: 'name', header: 'Name', render: (p) => p.name },
    { key: 'category', header: 'Category', render: (p) => p.category },
    { key: 'tracking', header: 'Tracking', render: (p) => (p.tracking_level === 'unit' ? 'Per unit' : 'In batches') },
    { key: 'active', header: 'Active', render: (p) => (p.active ? 'Yes' : 'No') },
  ]

  return (
    <section>
      <PageHeader title="Products">
        {!adding && can(user, PERM.addProduct) && <Button onClick={() => setAdding(true)}>Add product</Button>}
      </PageHeader>
      {adding && (
        <AddProduct
          onSaved={() => {
            setAdding(false)
            reload()
          }}
          onCancel={() => setAdding(false)}
        />
      )}
      <ErrorBanner message={error ? formErrorMessage(error) : null} onRetry={reload} />
      {loading && !data ? (
        <Loading label="Loading products" />
      ) : (
        <Table caption="Products" columns={columns} rows={data ?? []} rowKey={(p) => p.id} empty="No products yet." />
      )}
    </section>
  )
}
