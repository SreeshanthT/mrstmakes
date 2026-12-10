import { lazy, Suspense, useEffect, useRef, useState, type ReactNode } from 'react'
import { api, ApiError, errorMessage } from '../../api/client'
import { designs, type Design } from '../../api/designs'
import type { LithophaneOptions } from '../../api/types'
import { formatPrice } from '../../format'
import { turnstileToken } from '../../turnstile'
import Link from '../../Link'
import { useApi } from '../../useApi'
import AddToCart from '../Cart/AddToCart'
import QuoteStatus from '../Create/QuoteStatus'
import { readSavedQuote, saveQuote } from '../Create/quoteSession'

// the preview pulls in the heightmap worker and three.js: only when a design is open
const DesignPreview = lazy(() => import('./DesignPreview'))

const fromPrice = (d: Design) =>
  d.sizes.reduce((low, s) => (Number(s.price) < Number(low) ? s.price : low), d.sizes[0]?.price ?? '0')

/** One design: its sizes with prices, the lit preview, and Order (a quote that is ready at once). */
function DesignDetail({ design, options, onBack }: {
  design: Design
  options: LithophaneOptions | null
  onBack: () => void
}) {
  const [sizeId, setSizeId] = useState(design.sizes[0].size.id)
  const [step, setStep] = useState<'idle' | 'checking' | 'quoting'>('idle')
  const [problem, setProblem] = useState<string | null>(null)
  const [token, setToken] = useState<string | null>(null)
  const box = useRef<HTMLDivElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  useEffect(() => heading.current?.focus(), []) // a new view: say where we are
  const chosen = design.sizes.find((s) => s.size.id === sizeId) ?? design.sizes[0]
  const sizeOption = options?.sizes.find((s) => s.id === chosen.size.id) ?? null
  // printed ahead (#362): in stock it goes to the cart and ships from stock; otherwise it is printed to order
  const inStock = chosen.stock ?? null

  async function order() {
    setProblem(null)
    try {
      setStep('checking')
      const turnstile = await turnstileToken(box.current)
      setStep('quoting')
      const quote = await designs.quote(design.id, chosen.size.id, turnstile)
      saveQuote({ token: quote.token, sizeId: chosen.size.id })
      setToken(quote.token)
    } catch (err) {
      setProblem(err instanceof ApiError && err.status === 404
        ? 'This design is no longer on sale at this size. Please choose another.'
        : err instanceof ApiError || !(err instanceof Error) ? errorMessage(err) : err.message)
    } finally {
      setStep('idle')
    }
  }

  return (
    <section aria-label={design.name}>
      <button type="button" className="link-button" onClick={onBack}>← All designs</button>
      <h1 ref={heading} tabIndex={-1}>{design.name}</h1>
      {design.description && <p className="lead">{design.description}</p>}
      <div className="create-grid">
        <div>
          <img className="design-art" src={design.image_url} alt={`${design.name} artwork`} crossOrigin="anonymous" />
        </div>
        <div className="create-side">
          {sizeOption && (
            <Suspense fallback={<p role="status">Loading the 3D preview…</p>}>
              <DesignPreview imageUrl={design.image_url} size={sizeOption} />
            </Suspense>
          )}
          {token ? (
            <QuoteStatus token={token} onStartAgain={() => {
              saveQuote(null)
              setToken(null)
            }} />
          ) : (
            <>
              <fieldset className="size-choice">
                <legend>Size</legend>
                {design.sizes.map(({ size, price }) => (
                  <label key={size.id}>
                    <input type="radio" name="design-size" value={size.id} checked={size.id === chosen.size.id}
                      onChange={() => {
                        setSizeId(size.id)
                        setProblem(null)
                      }} />
                    {size.name}{size.addon_name && `, with ${size.addon_name.toLowerCase()}`}
                    {' '}<strong>{formatPrice(price)}</strong>
                  </label>
                ))}
              </fieldset>
              <p className="estimate-price">
                <span className="estimate-label">Price</span> {formatPrice(chosen.price)}
              </p>
              {inStock ? (
                <AddToCart key={chosen.size.id} lines={[{ product: inStock.sku, qty: 1 }]} />
              ) : (
                <>
                  <p className="design-stock-note">
                    Out of stock: printed to order, ships within {design.print_days ?? 7} days.
                  </p>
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

/** The ready-made lithophane designs on sale (docs/06 "GET /store/designs/"). `?d=<id>` opens one (a home page
 * Trending card links there); `tabs` is the product-line switch shown under the heading. */
export default function DesignsPage({ tabs = null }: { tabs?: ReactNode }) {
  const list = useApi((signal) => designs.list(signal))
  const options = useApi((signal) => api.get<LithophaneOptions>('/store/lithophane/options/', { signal }))
  const [open, setOpen] = useState<Design | null>(null)
  const [opener, setOpener] = useState<number | null>(null)
  // a quote from before a reload (a design or a photo): show where it is, never start a second one
  const [resume, setResume] = useState(readSavedQuote)
  const grid = useRef<HTMLUListElement>(null)
  // a link straight to one design: opened once the list is in
  const [wanted, setWanted] = useState(() => Number(new URLSearchParams(window.location.search).get('d')) || null)
  if (wanted !== null && list.data) {
    const found = list.data.find((d) => d.id === wanted)
    setWanted(null)
    // used once: a reload or a shared link later is the list (or the design then open), not this one again
    window.history.replaceState(null, '', window.location.pathname)
    if (found) {
      setOpener(found.id)
      setOpen(found)
    }
  }
  useEffect(() => {
    if (!open && opener !== null) grid.current?.querySelector<HTMLElement>(`[data-design="${opener}"]`)?.focus()
  }, [open, opener])

  if (resume) {
    const forget = () => {
      saveQuote(null)
      setResume(null)
    }
    return (
      <section aria-label="Your quote so far">
        <h1>Your lithophane quote</h1>
        <QuoteStatus token={resume.token} onStartAgain={forget} />
        <button type="button" className="link-button" onClick={forget}>Start a new one</button>
      </section>
    )
  }
  if (open) return <DesignDetail design={open} options={options.data ?? null} onBack={() => setOpen(null)} />
  return (
    <section aria-label="Shop designs">
      <h1>Ready-made designs</h1>
      <p className="lead">Our own artwork, made as a lithophane that glows when lit from behind.</p>
      {tabs}
      {list.error ? (
        <div className="banner" role="alert">
          <p>{errorMessage(list.error)}</p>
          <button type="button" className="btn btn-secondary" onClick={list.reload}>Try again</button>
        </div>
      ) : list.loading && !list.data ? (
        <p role="status">Loading designs…</p>
      ) : list.data && list.data.length === 0 ? (
        <p>No designs are on sale right now. You can still <Link href="/photo/lithophane">make one from your photo</Link>.</p>
      ) : (
        <ul ref={grid} className="designs" aria-label="Designs">
          {list.data?.map((d) => (
            <li key={d.id} className="design-card">
              <button type="button" className="design-pick" data-design={d.id} onClick={() => {
                setOpener(d.id)
                setOpen(d)
              }}>
                <img src={d.image_url} alt="" crossOrigin="anonymous" />
                <span className="size-name">{d.name}</span>
                <span className="size-price">from {formatPrice(fromPrice(d))}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
