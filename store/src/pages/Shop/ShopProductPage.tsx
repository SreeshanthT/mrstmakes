import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { CATEGORY_NAMES, shop } from '../../api/shop'
import { formatPrice } from '../../format'
import Link from '../../Link'
import { useApi } from '../../useApi'
import AddToCart, { WishButton } from '../Cart/AddToCart'

const whatsapp = (): string => (import.meta.env.VITE_WHATSAPP_NUMBER as string | undefined) ?? ''

/** /shop/<sku> (#338): one stocked product: its photos, description, specs, price and whether it is in stock. */
export default function ShopProductPage({ sku }: { sku: string }) {
  const item = useApi((signal) => shop.get(sku, signal))
  const [photo, setPhoto] = useState(0)
  const p = item.data
  if (item.error) {
    return (
      <section aria-label="Product">
        <Link href="/shop" className="link-button">← The shop</Link>
        <p className="problem" role="alert">{errorMessage(item.error)}</p>
      </section>
    )
  }
  if (!p) return <p role="status">Loading…</p>
  const number = whatsapp()
  const shown = p.images[Math.min(photo, p.images.length - 1)]
  return (
    <section aria-label={p.name}>
      <Link href="/shop" className="link-button">← The shop</Link>
      <div className="create-grid">
        <div>
          {shown && <img className="design-art" src={shown.url} alt={shown.alt} />}
          {p.images.length > 1 && (
            <ul className="shop-thumbs" aria-label="Photos">
              {p.images.map((img, i) => (
                <li key={img.url}>
                  <button type="button" aria-pressed={i === photo} onClick={() => setPhoto(i)}>
                    <img src={img.url} alt={`Photo ${i + 1}: ${img.alt}`} />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="create-side">
          <p className="eyebrow">{CATEGORY_NAMES[p.category] ?? p.category}</p>
          <h1>{p.name}</h1>
          <p className="estimate-price"><span className="estimate-label">Price</span> {formatPrice(p.price)}</p>
          <p className="muted">GST included. Free shipping in India.</p>
          {p.in_stock ? (
            <p>{p.few_left ? 'In stock: only a few left.' : 'In stock, ready to ship.'}</p>
          ) : (
            <p className="problem">Out of stock right now.</p>
          )}
          {p.in_stock && <AddToCart lines={[{ product: p.sku, qty: 1 }]} />}
          {!p.in_stock && number && (
            <a className="btn btn-secondary" href={`https://wa.me/${number}?text=${encodeURIComponent(`When will ${p.name} (${p.sku}) be back?`)}`}>
              Ask when it is back
            </a>
          )}
          <WishButton item={{ product: p.sku }} />
          {p.description && <p>{p.description}</p>}
          {p.specs.length > 0 && (
            <dl className="shop-specs">
              {p.specs.map((s) => (
                <div key={s.label}>
                  <dt>{s.label}</dt>
                  <dd>{s.value}</dd>
                </div>
              ))}
            </dl>
          )}
        </div>
      </div>
    </section>
  )
}
