import { useEffect, useState } from 'react'
import { errorMessage } from '../../api/client'
import { CATEGORY_NAMES, shop } from '../../api/shop'
import { formatPrice } from '../../format'
import Link from '../../Link'
import { useApi } from '../../useApi'

/** /shop (#338): our stocked products, ready to ship, with a chip per category. */
export default function ShopPage() {
  const [category, setCategory] = useState('')
  const list = useApi((signal) => shop.list('', signal))
  const [rows, setRows] = useState(list.data?.products ?? null)
  const [chipError, setChipError] = useState<unknown>(null)
  const [retry, setRetry] = useState(0)

  // a category asks the API again; "All" is the first answer
  useEffect(() => {
    if (!category) {
      setRows(list.data?.products ?? null)
      return
    }
    const controller = new AbortController()
    setRows(null)
    setChipError(null)
    shop.list(category, controller.signal).then((d) => setRows(d.products)).catch((err: unknown) => {
      if (!(err instanceof DOMException && err.name === 'AbortError')) setChipError(err)
    })
    return () => controller.abort()
  }, [category, list.data, retry])

  const categories = list.data?.categories ?? []
  return (
    <section aria-label="Shop">
      <h1>Shop</h1>
      <p className="lead">Things we print, test and keep in stock, ready to ship.</p>
      {categories.length > 1 && (
        <nav className="kind-tabs" aria-label="Categories">
          {['', ...categories].map((c) => (
            <button key={c || 'all'} type="button" className="link-button" aria-pressed={c === category}
              onClick={() => setCategory(c)}>
              {c ? CATEGORY_NAMES[c] ?? c : 'All'}
            </button>
          ))}
        </nav>
      )}
      {list.error || chipError ? (
        <div className="banner" role="alert">
          <p>{errorMessage(list.error ?? chipError)}</p>
          <button type="button" className="btn btn-secondary"
            onClick={list.error ? list.reload : () => setRetry((n) => n + 1)}>Try again</button>
        </div>
      ) : rows === null ? (
        <p role="status">Loading the shop…</p>
      ) : rows.length === 0 ? (
        <p>Nothing in the shop right now. Have a look at our <Link href="/designs">ready-made designs</Link>.</p>
      ) : (
        <ul className="product-grid" aria-label="Products">
          {rows.map((p) => (
            <li key={p.sku} className="product-card">
              <Link href={`/shop/${encodeURIComponent(p.sku)}`} className="product-link">
                <span className="product-media">
                  <img src={p.image_url} alt={p.image_alt} loading="lazy" />
                  {!p.in_stock && <span className="chip">Out of stock</span>}
                </span>
                <span className="product-body">
                  <span className="product-name">{p.name}</span>
                  <span className="product-price">{formatPrice(p.price)}</span>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
