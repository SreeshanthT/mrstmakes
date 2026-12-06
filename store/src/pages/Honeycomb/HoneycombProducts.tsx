import { useEffect, useState, type ReactNode } from 'react'
import { honeycomb } from '../../api/honeycomb'
import { formatPrice } from '../../format'
import { savedHoneycombQuote } from '../../honeycomb/session'
import Link from '../../Link'
import { HONEYCOMB_STYLES, type HoneycombStyle } from '../../navigate'
import './honeycomb.css'
import { PRODUCTS } from './products'

/** Each product's mark, as on the old honeycomb app's style buttons. */
function ProductMark({ style }: { style: HoneycombStyle }) {
  return (
    <svg viewBox="0 0 26 26" aria-hidden="true" className="hc-product-mark">
      {style === 'line' ? (
        <g fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
          <circle cx="13" cy="10" r="5.5" />
          <path d="M4 24c1.5-5 5-7.5 9-7.5s7.5 2.5 9 7.5" />
          <path d="M10.5 9.5h.01M15.5 9.5h.01M11 12.5c1.2 1 2.8 1 4 0" />
        </g>
      ) : (
        <>
          {style === 'duo' && <path d="M8 3h5l2.5 4.3L13 11.6H8L5.5 7.3z" fill="currentColor" />}
          <g fill="none" stroke="currentColor" strokeWidth="2">
            {style === 'honeycomb' && <path d="M8 3h5l2.5 4.3L13 11.6H8L5.5 7.3z" />}
            <path d="M15.5 11.6h5l2.5 4.3-2.5 4.3h-5L13 15.9z" />
            <path d="M8 14.4h5l2.5 4.3L13 23H8l-2.5-4.3z" />
          </g>
          {style === 'honeycomb' && <path d="M5 25h16" stroke="currentColor" strokeWidth="2" />}
        </>
      )}
    </svg>
  )
}

/** The lowest "from" price of a product's frames; undefined while loading, null when it has none to offer, 'error'
 * when the frames could not be read (a network blip is not "coming soon"). */
function useFromPrice(style: HoneycombStyle): string | null | undefined | 'error' {
  const [from, setFrom] = useState<string | null | undefined | 'error'>(undefined)
  useEffect(() => {
    const controller = new AbortController()
    honeycomb.options(style, controller.signal)
      .then((options) => {
        const prices = options.frames.map((f) => f.from_price).filter((p): p is string => p !== null)
        setFrom(prices.length ? prices.reduce((a, b) => (Number(a) <= Number(b) ? a : b)) : null)
      })
      .catch((err: unknown) => {
        if (!(err instanceof DOMException && err.name === 'AbortError')) setFrom('error')
      })
    return () => controller.abort()
  }, [style])
  return from
}

function ProductCard({ style }: { style: HoneycombStyle }) {
  const product = PRODUCTS[style]
  const from = useFromPrice(style)
  return (
    <li className="hc-product">
      <Link href={`/photo/honeycomb/${style}`} className="hc-product-link">
        <ProductMark style={style} />
        <span className="hc-product-name">{product.name}</span>
        <span className="hc-product-summary">{product.summary}</span>
        <span className="hc-product-price">
          {from === undefined ? 'Loading…' : from === 'error' ? 'See the prices inside'
            : from ? `from ${formatPrice(from)}` : 'Coming soon'}
        </span>
      </Link>
    </li>
  )
}

/** A piece the visitor was working on: its product once priced; 'any' for a photo ready but not priced yet (any
 * product can carry on with it). */
function useSavedPiece(): HoneycombStyle | 'any' | null {
  const [style, setStyle] = useState<HoneycombStyle | 'any' | null>(null)
  useEffect(() => {
    const token = savedHoneycombQuote()
    if (!token) return
    const controller = new AbortController()
    honeycomb.get(token, controller.signal)
      .then((quote) => {
        if (!quote.prepared_url) return
        setStyle(quote.settings ? (quote.settings.style ?? 'honeycomb') as HoneycombStyle : 'any')
      })
      .catch(() => undefined)
    return () => controller.abort()
  }, [])
  return style
}

/**
 * Honeycomb portraits (#328): the three products made from the customer's photo, each a card that opens its own
 * studio. Black & white and line art hang on the wall; the all-black honeycomb stands on a desk.
 */
export default function HoneycombProducts({ tabs = null }: { tabs?: ReactNode }) {
  const saved = useSavedPiece()
  return (
    <div className="hc">
      <section className="hc-hero">
        <p className="eyebrow">Honeycomb portraits</p>
        <h1>Your photo as honeycomb art</h1>
        <p className="hc-lede">
          Three ways to turn a portrait into a 3D-printed honeycomb. Pick one, upload a photo and see it live before
          you order.
        </p>
        {tabs}
      </section>
      {saved === 'any' ? (
        <p className="hc-continue" role="status">Your photo is ready: pick a product below to carry on with it.</p>
      ) : saved && (
        <p className="hc-continue" role="status">
          You have a piece in progress.{' '}
          <Link href={`/photo/honeycomb/${saved}`}>Carry on with your {PRODUCTS[saved].name.toLowerCase()}</Link>
        </p>
      )}
      <ul className="hc-products" aria-label="Honeycomb portraits">
        {HONEYCOMB_STYLES.map((style) => (
          <ProductCard key={style} style={style} />
        ))}
      </ul>
    </div>
  )
}
