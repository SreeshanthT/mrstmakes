import { useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Product } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader } from '../../ui/Panel'
import { DesignPanel } from '../products/DesignPanel'

/** The design's name, saved on its own. */
function NameForm({ product, onSaved }: { product: Product; onSaved: () => void }) {
  const [name, setName] = useState(product.name)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState(false)

  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    setSaved(false)
    try {
      await api.patch(`/products/${product.id}/`, { name: name.trim() })
      setSaved(true)
      onSaved()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="panel" aria-label="Name" onSubmit={(e) => void submit(e)} noValidate>
      <ErrorBanner message={formErrorMessage(error, ['name'])} />
      <div className="form-grid">
        <Field label="Name" errors={fieldErrors(error, 'name')} hint="Shown in the store.">
          <input value={name} maxLength={160} onChange={(e) => setName(e.target.value)} />
        </Field>
      </div>
      <div className="form-actions">
        <Button type="submit" variant="secondary" busy={busy} disabled={!name.trim() || name.trim() === product.name}>
          Save name
        </Button>
        {saved && <span className="muted" role="status">Saved.</span>}
      </div>
    </form>
  )
}

/** One lithophane design: its name, then artwork, sizes, prices and the store switches (DesignPanel). */
export default function DesignPage() {
  const { id } = useParams()
  const user = useUser()
  const canChange = can(user, PERM.changeProduct)
  const product = useApiData((signal) => api.get<Product>(`/products/${id}/`, { signal }), [id])

  if (product.loading && !product.data) return <Loading />
  if (!product.data) return <ErrorBanner message={formErrorMessage(product.error)} onRetry={product.reload} />
  const p = product.data
  return (
    <>
      <p><Link to="/designs?kind=lithophane">← All designs</Link></p>
      <PageHeader title={p.name} eyebrow="Lithophane design">
        <span className="muted">{p.sku}</span>
      </PageHeader>
      {canChange && <NameForm key={p.name} product={p} onSaved={product.reload} />}
      {p.is_design ? (
        <DesignPanel product={p} canChange={canChange} onChanged={product.reload} />
      ) : (
        <p>This product is no longer a ready-made design. <Link to={`/products/${p.id}`}>Open the product</Link>.</p>
      )}
    </>
  )
}
