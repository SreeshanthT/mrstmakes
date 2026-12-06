import { useState, type FormEvent } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Product } from '../../api/types'
import { formatMoney } from '../../format'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'

/**
 * The shop (#338): the price this stocked product sells at on the store (MRP, GST included) and whether it is
 * listed there. The Owner sets both, with the Website's suggested price beside it; everyone else only sees them.
 */
export default function ShopCard({ product, canPrice, onChanged }: {
  product: Product
  canPrice: boolean
  onChanged: () => void
}) {
  const [price, setPrice] = useState(product.store_price ?? '')
  const [listed, setListed] = useState(Boolean(product.shop_published))
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const suggested = product.suggested_store_price

  async function save(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const body: Record<string, unknown> = {}
      const typed = price.trim() === '' ? null : price.trim()
      if (typed !== (product.store_price ?? null)) body.store_price = typed
      if (listed !== Boolean(product.shop_published)) body.shop_published = listed
      if (Object.keys(body).length) await api.post<Product>(`/products/${product.id}/shop/`, body)
      onChanged()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="panel" aria-label="Shop" onSubmit={(e) => void save(e)} noValidate>
      <h2>Shop</h2>
      <p className="muted">Sold from stock on the store at this price, GST included, once it is listed.</p>
      <ErrorBanner message={formErrorMessage(error, ['store_price', 'shop_published'])} />
      {suggested && (
        <p>
          Suggested for the Website: <strong>{formatMoney(suggested.price)}</strong>{' '}
          <span className="muted">
            ({suggested.from === 'batch' ? 'from the latest QC’d batch' : 'estimated from the print configuration'})
          </span>{' '}
          {canPrice && (
            <button type="button" className="link-button" onClick={() => setPrice(suggested.price)}>Use suggested</button>
          )}
        </p>
      )}
      <div className="form-grid">
        <Field label="Store price (₹, GST included)" errors={fieldErrors(error, 'store_price')}>
          <input inputMode="decimal" value={price} disabled={!canPrice} onChange={(e) => setPrice(e.target.value)} />
        </Field>
        <Field label="Listed in the shop" errors={fieldErrors(error, 'shop_published')}
          hint={!listed && product.shop_problem ? product.shop_problem : undefined}>
          <input type="checkbox" checked={listed} disabled={!canPrice} onChange={(e) => setListed(e.target.checked)} />
        </Field>
      </div>
      {canPrice && (
        <div className="form-actions">
          <Button type="submit" busy={busy}>Save shop settings</Button>
        </div>
      )}
    </form>
  )
}
