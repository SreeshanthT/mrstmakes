import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Product, ProductPart } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'
import { Table, type Column } from '../../ui/Table'
import { DesignPanel } from './DesignPanel'
import ProductDetails from './ProductDetails'
import ShopCard from './ShopCard'
import { PartStock } from './PartStock'

interface PartValues {
  name: string
  qty_per_product: string
  weight_g: string
  active: boolean
}

const FIELDS = ['name', 'qty_per_product', 'weight_g', 'active']

/** Add a part, or edit one: name, pieces in one product, weight of one piece, active. */
function PartForm({
  productId,
  part,
  onSaved,
  onCancel,
}: {
  productId: number
  part?: ProductPart
  onSaved: () => void
  onCancel: () => void
}) {
  const [values, setValues] = useState<PartValues>({
    name: part?.name ?? '',
    qty_per_product: String(part?.qty_per_product ?? 1),
    weight_g: part?.weight_g ?? '0',
    active: part?.active ?? true,
  })
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    // the numbers go as typed: the API checks them and says what is wrong
    const body = { ...values, name: values.name.trim(), qty_per_product: values.qty_per_product.trim() }
    try {
      if (part) await api.patch(`/parts/${part.id}/`, body)
      else await api.post(`/products/${productId}/parts/`, body)
      onSaved()
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <Panel title={part ? `Edit part ${part.name}` : 'Add part'}>
      <form onSubmit={submit} noValidate>
        <ErrorBanner message={formErrorMessage(error, FIELDS)} />
        <div className="form-grid">
          <Field label="Part name" errors={fieldErrors(error, 'name')} hint="As the objects are named in the slicer, e.g. Leg">
            <input value={values.name} onChange={(e) => setValues({ ...values, name: e.target.value })} required />
          </Field>
          <Field label="Pieces in one product" errors={fieldErrors(error, 'qty_per_product')}>
            <input
              inputMode="numeric"
              value={values.qty_per_product}
              onChange={(e) => setValues({ ...values, qty_per_product: e.target.value })}
            />
          </Field>
          <Field label="Weight of one piece (g)" errors={fieldErrors(error, 'weight_g')} hint="Shares a print's cost between its parts">
            <input inputMode="decimal" value={values.weight_g} onChange={(e) => setValues({ ...values, weight_g: e.target.value })} />
          </Field>
          {part && (
            <label className="checkbox">
              <input type="checkbox" checked={values.active} onChange={(e) => setValues({ ...values, active: e.target.checked })} />
              Active (an inactive part is no longer printed)
            </label>
          )}
        </div>
        <div className="form-actions">
          <Button type="submit" busy={busy}>
            Save part
          </Button>
          <Button variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Panel>
  )
}

type Editing = { mode: 'add' } | { mode: 'edit'; part: ProductPart } | null

export default function ProductPage() {
  const { id } = useParams()
  const user = useUser()
  const product = useApiData((signal) => api.get<Product>(`/products/${id}/`, { signal }), [id])
  const parts = useApiData((signal) => api.get<ProductPart[]>(`/products/${id}/parts/`, { signal }), [id])
  const [editing, setEditing] = useState<Editing>(null)
  const [aliasError, setAliasError] = useState<unknown>(null)
  const [forgetting, setForgetting] = useState<number | null>(null)
  const canChange = can(user, PERM.changePart)

  async function forget(aliasId: number) {
    setAliasError(null)
    setForgetting(aliasId)
    try {
      await api.delete(`/aliases/${aliasId}/`)
      parts.reload()
    } catch (err) {
      setAliasError(err)
    } finally {
      setForgetting(null)
    }
  }

  const columns: Column<ProductPart>[] = [
    { key: 'name', header: 'Part', render: (p) => p.name },
    { key: 'qty', header: 'In one product', align: 'right', render: (p) => `× ${p.qty_per_product}` },
    { key: 'weight', header: 'Weight', align: 'right', render: (p) => `${Number(p.weight_g)} g` },
    { key: 'active', header: 'Active', render: (p) => (p.active ? 'Yes' : 'No') },
    {
      key: 'aliases',
      header: 'Remembered names',
      render: (p) =>
        p.aliases.length === 0 ? (
          <span className="muted">—</span>
        ) : (
          <ul className="plain-list">
            {p.aliases.map((a) => (
              <li key={a.id}>
                {a.alias}{' '}
                {canChange && (
                  <button
                    type="button"
                    className="link-button"
                    disabled={forgetting !== null}
                    onClick={() => void forget(a.id)}
                  >
                    Forget<span className="visually-hidden"> {a.alias}</span>
                  </button>
                )}
              </li>
            ))}
          </ul>
        ),
    },
  ]
  if (canChange) columns.push({
    key: 'edit',
    header: '',
    render: (p) => (
      <button type="button" className="link-button" onClick={() => setEditing({ mode: 'edit', part: p })}>
        Edit<span className="visually-hidden"> part {p.name}</span>
      </button>
    ),
  })

  if (product.loading && !product.data) return <Loading label="Loading product" />
  if (!product.data) return <ErrorBanner message={formErrorMessage(product.error)} onRetry={product.reload} />
  const p = product.data
  const perUnit = p.tracking_level === 'unit'

  return (
    <section>
      <p>
        <Link to="/products">← Products</Link>
      </p>
      <PageHeader title={`${p.sku} ${p.name}`}>
        {!editing && !perUnit && can(user, PERM.addPart) && <Button onClick={() => setEditing({ mode: 'add' })}>Add part</Button>}
      </PageHeader>
      {!perUnit && can(user, PERM.viewStock) && (
        <p>
          <Link to={`/stock/${p.id}`}>Stock and ledger</Link>
        </p>
      )}
      {perUnit ? (
        <p className="muted">Made to order and tracked per unit: it has no parts.</p>
      ) : (
        <p className="muted">
          A product without parts is printed as a whole. With parts, a batch counts complete products from the parts
          printed.
        </p>
      )}
      {editing && (
        <PartForm
          key={editing.mode === 'edit' ? editing.part.id : 'new'}
          productId={p.id}
          part={editing.mode === 'edit' ? editing.part : undefined}
          onSaved={() => {
            setEditing(null)
            parts.reload()
          }}
          onCancel={() => setEditing(null)}
        />
      )}
      <ErrorBanner message={aliasError ? formErrorMessage(aliasError) : null} />
      <ErrorBanner message={parts.error ? formErrorMessage(parts.error) : null} onRetry={parts.reload} />
      {parts.loading && !parts.data ? (
        <Loading label="Loading parts" />
      ) : (
        <Table caption="Parts" columns={columns} rows={parts.data ?? []} rowKey={(row) => row.id} empty="No parts: printed as a whole." />
      )}
      {!perUnit && can(user, PERM.viewPartStock) && (parts.data ?? []).length > 0 && <PartStock productId={p.id} />}
      {!perUnit && (
        <ProductDetails key={p.id} product={p} canChange={can(user, PERM.changeProduct)}
          showCost={can(user, PERM.viewCosts)} canSeeProfiles={can(user, PERM.viewProfiles)}
          onChanged={() => product.reload()} />
      )}
      {!perUnit && !p.is_design && (
        <ShopCard key={`shop-${p.id}-${p.store_price ?? ''}-${p.shop_published}`} product={p} canPrice={can(user, PERM.priceProduct)} onChanged={() => product.reload()} />
      )}
      {perUnit && p.category === 'lithophane' && (
        <DesignPanel product={p} canChange={can(user, PERM.changeProduct)} onChanged={product.reload} />
      )}
    </section>
  )
}
