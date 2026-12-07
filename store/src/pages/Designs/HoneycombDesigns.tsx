import { useCallback, useEffect, useRef, useState } from 'react'
import { PRODUCTS } from '../Honeycomb/products'
import { HONEYCOMB_STYLES, type HoneycombStyle } from '../../navigate'
import { ApiError, errorMessage } from '../../api/client'
import { honeycombDesigns, type HoneycombDesign } from '../../api/designs'
import { honeycomb, type HcQuote } from '../../api/honeycomb'
import { formatPrice } from '../../format'
import Link from '../../Link'
import { turnstileToken } from '../../turnstile'
import { useApi } from '../../useApi'
import { saveDesignQuote as save, savedDesignQuote, type SavedDesignQuote } from '../../honeycomb/designSession'
import CheckoutForm from '../Checkout/CheckoutForm'
import AddToCart, { StandCard, WishButton } from '../Cart/AddToCart'

const SHAPE: Record<string, string> = { rect: 'rectangle', hexagon: 'hexagon', circle: 'circle' }

const fromPrice = (d: HoneycombDesign) =>
  d.frames.reduce((low, f) => (Number(f.price) < Number(low) ? f.price : low), d.frames[0]?.price ?? '0')

/** One honeycomb design: its frames with prices, then Order (priced and accepted at once) and checkout. */
function Detail({ design }: { design: HoneycombDesign }) {
  const [frameId, setFrameId] = useState(design.frames[0]?.frame.id ?? 0)
  const [step, setStep] = useState<'idle' | 'checking' | 'quoting'>('idle')
  const [problem, setProblem] = useState<string | null>(null)
  const [quote, setQuote] = useState<{ token: string; price: string; frame: string } | null>(null)
  const [resuming, setResuming] = useState(() => savedDesignQuote(design.id))
  const box = useRef<HTMLDivElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), [])
  const chosen = design.frames.find((f) => f.frame.id === frameId) ?? design.frames[0]
  // the frame's desk stand, while in stock (#340): with it, the piece and the stand go to the cart together
  const [standOn, setStandOn] = useState(false)
  const standOffer = chosen?.stand ?? null
  // printed ahead (#361): in stock it goes to the cart and ships from stock; otherwise it is printed to order
  const inStock = chosen?.stock ?? null
  const [standSku, setStandSku] = useState<string | null>(null)

  // a quote from before a reload: back to its checkout while it can still be ordered
  useEffect(() => {
    if (!resuming) return
    let live = true
    honeycomb.get(resuming.token).then((q: HcQuote) => {
      if (!live) return
      if ((q.status === 'priced' || q.status === 'ordered') && q.final_price) {
        setQuote({ token: q.token, price: q.final_price, frame: resuming.frame })
        setStandSku(resuming.stand ?? null)  // a reload keeps the stand chosen (#340)
      } else {
        save(null)
      }
      setResuming(null)
    }).catch(() => {
      if (!live) return
      save(null)
      setResuming(null)
    })
    return () => {
      live = false
    }
  }, [resuming])

  async function order() {
    if (!chosen) return
    setProblem(null)
    try {
      setStep('checking')
      const turnstile = await turnstileToken(box.current)
      setStep('quoting')
      const made = await honeycombDesigns.quote(design.id, chosen.frame.id, turnstile)
      const frame = `${chosen.frame.name} ${SHAPE[chosen.frame.shape] ?? ''}`.trim()
      const stand = standOn && standOffer ? standOffer.sku : null  // chosen with the frame (#340)
      save({ token: made.token, design: design.id, name: design.name, frame, style: design.style, stand })
      setQuote({ token: made.token, price: made.final_price ?? chosen.price, frame })
      setStandSku(stand)
    } catch (err) {
      setProblem(err instanceof ApiError && err.status === 404
        ? 'This design is no longer on sale in that frame. Please choose another.'
        : err instanceof ApiError || !(err instanceof Error) ? errorMessage(err) : err.message)
    } finally {
      setStep('idle')
    }
  }

  const startAgain = () => {
    save(null)
    setQuote(null)
  }

  return (
    <section aria-label={design.name}>
      <Link href={`/designs/honeycomb?style=${design.style ?? 'honeycomb'}`} className="link-button">
        ← More {PRODUCTS[(design.style ?? 'honeycomb') as HoneycombStyle].name.toLowerCase()} designs
      </Link>
      <p className="eyebrow">{PRODUCTS[(design.style ?? 'honeycomb') as HoneycombStyle].name}</p>
      <h1 ref={heading} tabIndex={-1}>{design.name}</h1>
      {design.description && <p className="lead">{design.description}</p>}
      <WishButton item={{ honeycomb_design: design.id }} />
      <div className="create-grid">
        <div>
          <img className="design-art" src={design.image_url} alt={`${design.name} artwork`} />
        </div>
        <div className="create-side">
          {resuming ? (
            <p role="status">Opening your order…</p>
          ) : quote ? (
            <div className="checkout-wrap">
              <p className="estimate-price"><span className="estimate-label">Price</span> {formatPrice(quote.price)}</p>
              {standSku ? (
                <>
                  <AddToCart lines={[{ quote: quote.token }, { product: standSku, qty: 1 }]}
                    label="Add the piece and the desk stand to the cart"
                    onAdded={() => save(null)} />
                  <button type="button" className="link-button" onClick={() => {
                    setStandSku(null)
                    const saved = savedDesignQuote(design.id)
                    if (saved) save({ ...saved, stand: null })
                  }}>Order it without the stand</button>
                </>
              ) : (
              <CheckoutForm quoteToken={quote.token} price={quote.price} productName={PRODUCTS[(design.style ?? 'honeycomb') as HoneycombStyle].productName}
                sizeName={quote.frame} design={design.name} onStartAgain={startAgain}
                clearSession={() => save(null)} />
              )}
            </div>
          ) : design.frames.length === 0 ? (
            <p>This design is not on sale in any frame right now.</p>
          ) : (
            <>
              <fieldset className="size-choice">
                <legend>Frame</legend>
                {design.frames.map(({ frame, price }) => (
                  <label key={frame.id}>
                    <input type="radio" name="design-frame" value={frame.id} checked={frame.id === chosen.frame.id}
                      onChange={() => setFrameId(frame.id)} />
                    {frame.name} {SHAPE[frame.shape] ?? ''}{frame.addon_name && `, with ${frame.addon_name.toLowerCase()}`}
                    {' '}<strong>{formatPrice(price)}</strong>
                  </label>
                ))}
              </fieldset>
              <p className="estimate-price"><span className="estimate-label">Price</span> {formatPrice(chosen.price)}</p>
              {!inStock && (
                <p className="design-stock-note">
                  Out of stock: printed to order, ships within {design.print_days ?? 7} days. No photo needed.
                </p>
              )}
              {standOffer && <StandCard offer={standOffer} checked={standOn} onChange={setStandOn} />}
              {inStock ? (
                <AddToCart key={`${chosen.frame.id}-${standOn}`}
                  lines={[{ product: inStock.sku, qty: 1 }, ...(standOn && standOffer ? [{ product: standOffer.sku, qty: 1 }] : [])]}
                  label={standOn && standOffer ? 'Add the piece and the desk stand to the cart' : 'Add to cart'} />
              ) : (
                <>
                  <div ref={box} className="turnstile" />
                  <button type="button" className="btn btn-primary" disabled={step !== 'idle'} onClick={() => void order()}>
                    Order this design
                  </button>
                  {step !== 'idle' && (
                    <p role="status">{step === 'checking' ? 'Checking you are not a robot…' : 'Getting your price…'}</p>
                  )}
                  {problem && <p className="problem" role="alert">{problem}</p>}
                </>
              )}
            </>
          )}
        </div>
      </div>
    </section>
  )
}

/** A design ordered in this tab that is no longer on sale: its quote still holds its price, and an order already
 * placed can still be paid (the sale check is made when the order is placed, not when it is paid). */
function ResumeOrder({ saved, onGone }: { saved: SavedDesignQuote; onGone: () => void }) {
  const [quote, setQuote] = useState<HcQuote | null>(null)
  useEffect(() => {
    let live = true
    honeycomb.get(saved.token).then((q) => {
      if (!live) return
      if ((q.status === 'priced' || q.status === 'ordered') && q.final_price) setQuote(q)
      else onGone()
    }).catch(() => live && onGone())
    return () => {
      live = false
    }
  }, [saved, onGone])
  if (!quote?.final_price) return <p role="status">Opening your order…</p>
  return (
    <section aria-label={saved.name || 'Your order'}>
      <p className="eyebrow">{PRODUCTS[(saved.style ?? 'honeycomb') as HoneycombStyle].name}</p>
      <h1>{saved.name || 'Your honeycomb order'}</h1>
      <div className="create-side">
        <p className="estimate-price"><span className="estimate-label">Price</span> {formatPrice(quote.final_price)}</p>
        <CheckoutForm quoteToken={quote.token} price={quote.final_price} productName={PRODUCTS[(saved.style ?? 'honeycomb') as HoneycombStyle].productName}
          sizeName={saved.frame} design={saved.name || 'Honeycomb design'} onStartAgain={onGone}
          clearSession={() => save(null)} />
      </div>
    </section>
  )
}

function NotOnSale({ id }: { id: number }) {
  const [saved, setSaved] = useState(() => savedDesignQuote(id))
  const gone = useCallback(() => {
    save(null)
    setSaved(null)
  }, [])
  if (saved) return <ResumeOrder saved={saved} onGone={gone} />
  return (
    <section aria-label="Design not found">
      <h1>This design is not on sale</h1>
      <p>It may have been taken off the shop. <Link href="/designs/honeycomb">See the honeycomb designs on sale</Link>.</p>
    </section>
  )
}

/** What each product's design card says it is (#329). */
const CHIPS: Record<HoneycombStyle, string> = {
  duo: 'Black & white · two colours', honeycomb: 'All black · with an optional desk stand', line: 'Line art · two colours',
}

/** The product a `?style=` asks for, or null for every product. */
function styleAsked(): HoneycombStyle | null {
  const style = new URLSearchParams(window.location.search).get('style')
  return style && (HONEYCOMB_STYLES as string[]).includes(style) ? style as HoneycombStyle : null
}

/** Ready-made honeycomb designs (docs/06 "GET /store/designs/?kind=honeycomb"); `id` opens one. The list shows one
 * product's with `?style=` (#329), with a chip per product. */
export default function HoneycombDesigns({ id }: { id: number | null }) {
  const list = useApi((signal) => honeycombDesigns.list(signal))
  if (list.error) {
    return (
      <div className="banner" role="alert">
        <p>{errorMessage(list.error)}</p>
        <button type="button" className="btn btn-secondary" onClick={list.reload}>Try again</button>
      </div>
    )
  }
  if (list.loading && !list.data) return <p role="status">Loading designs…</p>
  const designs = list.data ?? []
  if (id !== null) {
    const design = designs.find((d) => d.id === id)
    if (design) return <Detail key={design.id} design={design} />
    return <NotOnSale id={id} />
  }
  if (designs.length === 0) {
    return <p>No honeycomb designs are on sale right now. You can still <Link href="/photo/honeycomb">make one from your photo</Link>.</p>
  }
  const only = styleAsked()
  const shown = only ? designs.filter((d) => (d.style ?? 'honeycomb') === only) : designs
  return (
    <>
      <nav className="kind-tabs" aria-label="Honeycomb product">
        <Link href="/designs/honeycomb" aria-current={only === null ? 'page' : undefined}>All</Link>
        {HONEYCOMB_STYLES.map((st) => (
          <Link key={st} href={`/designs/honeycomb?style=${st}`} aria-current={only === st ? 'page' : undefined}>
            {PRODUCTS[st].name}
          </Link>
        ))}
      </nav>
      {shown.length === 0 && only ? (
        <p>No {PRODUCTS[only].name.toLowerCase()} designs are on sale right now. You can still{' '}
          <Link href={`/photo/honeycomb/${only}`}>make one from your photo</Link>.</p>
      ) : (
    <ul className="product-grid" aria-label="Honeycomb designs">
      {shown.map((d) => (
        <li key={d.id} className="product-card">
          <Link href={`/designs/honeycomb/${d.id}`} className="product-link">
            <span className="product-media">
              <img src={d.image_url} alt="" loading="lazy" />
              <span className="chip">{CHIPS[(d.style ?? 'honeycomb') as HoneycombStyle]}</span>
            </span>
            <span className="product-body">
              <span className="product-name">{d.name}</span>
              <span className="product-price">from {formatPrice(fromPrice(d))}</span>
            </span>
          </Link>
        </li>
      ))}
    </ul>
      )}
    </>
  )
}
