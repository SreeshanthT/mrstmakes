import { useState } from 'react'
import { api, errorMessage } from './api/client'
import type { LithophaneOptions, SizeOption } from './api/types'
import { cm, formatPrice } from './format'
import CreatePage from './pages/Create/CreatePage'
import QuoteStatus from './pages/Create/QuoteStatus'
import { readSavedQuote, saveQuote } from './pages/Create/quoteSession'
import { orderToken, usePath } from './navigate'
import DesignsPage from './pages/Designs/DesignsPage'
import HoneycombPage from './pages/Honeycomb/HoneycombPage'
import OrderStatusPage from './pages/OrderStatus/OrderStatusPage'
import Privacy from './pages/Privacy'
import { useApi } from './useApi'

/** The store shell: brand header, the page for the path, footer. */
export default function App() {
  const path = usePath()
  const token = orderToken(path)
  let page = <Shop />
  if (token) page = <OrderStatusPage token={token} />
  else if (path.replace(/\/+$/, '') === '/privacy') page = <Privacy />
  else if (path.replace(/\/+$/, '') === '/designs') page = <DesignsPage />
  else if (path.replace(/\/+$/, '') === '/honeycomb') page = <HoneycombPage />
  return (
    <div className="shell">
      <header className="shell-header">
        <a className="wordmark" href="/">
          Mr. ST Makes
        </a>
        <span className="tagline">Lithophane photo gifts</span>
        <nav className="shell-nav" aria-label="Shop">
          <a href="/">Your photo</a>
          <a href="/designs">Shop designs</a>
          <a href="/honeycomb">Honeycomb wall art</a>
        </nav>
      </header>
      <main className="shell-main">{page}</main>
      <footer className="shell-footer">
        © Mr. ST Makes, Kerala · <a href="/privacy">Privacy and terms</a>
      </footer>
    </div>
  )
}

/** The shop: the sizes from the API, then the photo builder, quote and checkout. */
function Shop() {
  const { data, error, loading, reload } = useApi((signal) =>
    api.get<LithophaneOptions>('/store/lithophane/options/', { signal }),
  )
  const [chosen, setChosen] = useState<SizeOption | null>(null)
  // a quote from before a reload: show where it is first
  const [resume, setResume] = useState(readSavedQuote)

  return (
    <>
        {resume ? (
          <section aria-label="Your quote so far">
            <h2>Your lithophane quote</h2>
            <QuoteStatus token={resume.token} onStartAgain={() => {
              saveQuote(null)
              setResume(null)
            }} />
            <button type="button" className="link-button" onClick={() => {
              saveQuote(null)
              setResume(null)
            }}>
              Start a new one
            </button>
          </section>
        ) : chosen ? (
          <CreatePage sizes={data?.sizes ?? [chosen]} initial={chosen} onBack={() => setChosen(null)} />
        ) : (
          <>
        <h1>Your photo, glowing in 3D</h1>
        <p className="lead">Pick a size, add a photo, see it lit up, and get the price before you order.</p>
        {error ? (
          <div className="banner" role="alert">
            <p>{errorMessage(error)}</p>
            <button type="button" className="btn btn-secondary" onClick={reload}>
              Try again
            </button>
          </div>
        ) : loading && !data ? (
          <p role="status">Loading sizes…</p>
        ) : data && data.sizes.length === 0 ? (
          <p>No sizes are on offer right now. Please check back soon.</p>
        ) : (
          <ul className="sizes" aria-label="Sizes">
            {data?.sizes.map((size) => (
              <li key={size.id} className="size-card">
                <button type="button" className="size-pick" onClick={() => setChosen(size)}>
                  <span className="visually-hidden">Choose </span>
                  <span className="size-name">{size.name}</span>
                <span className="size-dims">
                  {cm(size.width_mm)} × {cm(size.height_mm)} cm
                </span>
                {size.addon_name && <span className="size-addon">With {size.addon_name.toLowerCase()}</span>}
                <span className="size-price">
                  {size.from_price ? `from ${formatPrice(size.from_price)}` : 'Price not available right now'}
                </span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {data && <p className="muted">Ready to ship in about {data.turnaround_days} days after payment.</p>}
          </>
        )}
    </>
  )
}
