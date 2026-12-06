import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, errorMessage } from './api/client'
import type { LithophaneOptions, SizeOption } from './api/types'
import { cm, formatPrice } from './format'
import CreatePage from './pages/Create/CreatePage'
import QuoteStatus from './pages/Create/QuoteStatus'
import { readSavedQuote, saveQuote } from './pages/Create/quoteSession'
import Link from './Link'
import { placeOf, replacePath, useLocation, type HoneycombStyle, type PhotoKind } from './navigate'
import DesignsPage from './pages/Designs/DesignsPage'
import HoneycombDesigns from './pages/Designs/HoneycombDesigns'
import HomePage from './pages/Home/HomePage'
import HoneycombPage from './pages/Honeycomb/HoneycombPage'
import HoneycombProducts from './pages/Honeycomb/HoneycombProducts'
import OrderStatusPage from './pages/OrderStatus/OrderStatusPage'
import Privacy from './pages/Privacy'
import AccountPage from './pages/Account/AccountPage'
import ShopPage from './pages/Shop/ShopPage'
import CartPage from './pages/Cart/CartPage'
import { useCartCount } from './api/cart'
import ShopProductPage from './pages/Shop/ShopProductPage'
import { useAccount } from './api/account'
import { useApi } from './useApi'
import logoBlack from '../../branding/mr-st-makes-logo-black.svg'
import logoWhite from '../../branding/mr-st-makes-logo-white.svg'

/** A row of product-line tabs: each is a link of its own, so it can be shared and Back works. */
function KindTabs({ label, base, kind }: { label: string; base: string; kind: PhotoKind }) {
  return (
    <nav className="kind-tabs" aria-label={label}>
      {(['lithophane', 'honeycomb'] as const).map((k) => (
        <Link key={k} href={`${base}/${k}`} aria-current={k === kind ? 'page' : undefined}>
          {k === 'lithophane' ? 'Lithophane' : 'Honeycomb portrait'}
        </Link>
      ))}
    </nav>
  )
}

/** Your photo: a lithophane or a honeycomb portrait made from the customer's own picture. The honeycomb is three
 * products (#328): their cards, then each one's studio. */
function YourPhoto({ kind, style }: { kind: PhotoKind; style?: HoneycombStyle }) {
  const tabs = <KindTabs label="Made from your photo" base="/photo" kind={kind} />
  if (kind === 'lithophane') return <Shop tabs={tabs} />
  return style ? <HoneycombPage key={style} tabs={tabs} style={style} /> : <HoneycombProducts tabs={tabs} />
}

/** Shop designs: the ready-made designs of each product line. */
function ShopDesigns({ kind, id }: { kind: PhotoKind; id: number | null }) {
  const tabs = <KindTabs label="Product line" base="/designs" kind={kind} />
  if (kind === 'lithophane') return <DesignsPage tabs={tabs} />
  if (id !== null) return <HoneycombDesigns id={id} />
  return (
    <section aria-label="Shop designs">
      <h1>Ready-made designs</h1>
      <p className="lead">Our own artwork as a honeycomb portrait: pick a product and a frame and order, no photo needed.</p>
      {tabs}
      <HoneycombDesigns id={null} />
    </section>
  )
}

/** The store shell: brand header, the page for the path, footer (docs/04 "Store pages"). */
export default function App() {
  const { path, visit } = useLocation()
  const me = useAccount()
  const inCart = useCartCount()
  const place = placeOf(path)
  const main = useRef<HTMLElement>(null)
  useEffect(() => {
    const now = placeOf(path)
    // an old link: its page moved (keeping its query, e.g. utm_source)
    if (now.page === 'moved') replacePath(now.to + window.location.search + window.location.hash)
  }, [path])
  useEffect(() => {
    // a new page: where a screen reader or keyboard user goes on from (not on the first load)
    if (visit > 0) main.current?.focus({ preventScroll: true })
  }, [visit])

  let page = <HomePage />
  if (place.page === 'order') page = <OrderStatusPage token={place.token} />
  else if (place.page === 'privacy') page = <Privacy />
  else if (place.page === 'account') page = <AccountPage />
  else if (place.page === 'cart') page = <CartPage />
  else if (place.page === 'shop') page = place.sku ? <ShopProductPage key={place.sku} sku={place.sku} /> : <ShopPage />
  else if (place.page === 'photo') page = <YourPhoto kind={place.kind} style={place.style} />
  else if (place.page === 'moved') page = <YourPhoto kind="honeycomb" />
  else if (place.page === 'designs') page = <ShopDesigns kind={place.kind} id={place.id} />
  const section = place.page === 'photo' || place.page === 'moved' ? 'photo' : place.page
  const link = (to: string, label: string, here: boolean) => (
    <Link href={to} aria-current={here ? 'page' : undefined}>
      {label}
    </Link>
  )
  return (
    <div className="shell">
      <header className="shell-header">
        <Link className="brand" href="/">
          <img src={logoBlack} alt="Mr. ST Makes" />
        </Link>
        <nav className="shell-nav" aria-label="Shop">
          {link('/', 'Home', section === 'home')}
          {link('/photo/lithophane', 'Your photo', section === 'photo')}
          {link('/designs', 'Shop designs', section === 'designs')}
          {link('/shop', 'Shop', section === 'shop')}
          {link('/cart', inCart ? `Cart (${inCart})` : 'Cart', section === 'cart')}
          {link('/account', me ? 'Account' : 'Sign in', section === 'account')}
        </nav>
      </header>
      <main className="shell-main" ref={main} tabIndex={-1}>
        <div key={visit} className="page">{page}</div>
      </main>
      <footer className="shell-footer">
        <div className="footer-inner">
          <div className="footer-brand">
            <img src={logoWhite} alt="Mr. ST Makes" />
            <p>3D-printed gifts and decor, made one at a time in Kerala, India.</p>
          </div>
          <nav className="footer-links" aria-label="Footer">
            <Link href="/photo/lithophane">Lithophane photo gifts</Link>
            <Link href="/photo/honeycomb">Honeycomb portraits</Link>
            <Link href="/designs">Ready-made designs</Link>
            <Link href="/shop">The shop</Link>
            <Link href="/privacy">Privacy and terms</Link>
          </nav>
        </div>
        <p className="footer-legal">© Mr. ST Makes, Kerala</p>
      </footer>
    </div>
  )
}

/** The shop: the sizes from the API, then the photo builder, quote and checkout. */
function Shop({ tabs = null }: { tabs?: ReactNode }) {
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
        <p className="eyebrow">Lithophane photo gifts</p>
        <h1>Your photo, glowing in 3D</h1>
        <p className="lead">Pick a size, add a photo, see it lit up, and get the price before you order.</p>
        {tabs}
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
