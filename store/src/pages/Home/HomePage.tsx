import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { designHref, home, type ShowcaseCard } from '../../api/home'
import { formatPrice } from '../../format'
import Link from '../../Link'
import { savedDesignQuote } from '../../honeycomb/designSession'
import { savedHoneycombQuote } from '../../honeycomb/session'
import { useApi } from '../../useApi'
import { readSavedQuote } from '../Create/quoteSession'

const BADGE: Record<ShowcaseCard['badge'], string | null> = { none: null, new: 'New', coming_soon: 'Coming soon' }

/** A workshop card: a link when it has one, a plain card (often "Coming soon") when not. */
function Showcase({ card }: { card: ShowcaseCard }) {
  const body = (
    <>
      <span className="product-media">
        {card.image_url ? <img src={card.image_url} alt="" loading="lazy" /> : <span className="product-media-empty" aria-hidden="true" />}
        {BADGE[card.badge] && <span className={`chip chip-${card.badge}`}>{BADGE[card.badge]}</span>}
      </span>
      <span className="product-body">
        <span className="product-name">{card.title}</span>
        {card.text && <span className="product-text">{card.text}</span>}
      </span>
    </>
  )
  return (
    <li className="product-card">
      {card.link ? <Link href={card.link} className="product-link">{body}</Link> : <div className="product-link is-static">{body}</div>}
    </li>
  )
}

/** A featured honeycomb design's chip: which of the three products it is (#329). */
const HONEYCOMB_CHIP: Record<'honeycomb' | 'duo' | 'line', string> = {
  honeycomb: 'Honeycomb · all black', duo: 'Black & white', line: 'Line art',
}

/** An order under way in this tab (a reload, or Home from another page): where to go back to it. */
function underWay(): { href: string; what: string } | null {
  const design = savedDesignQuote()
  if (design) return { href: `/designs/honeycomb/${design.design}`, what: `your ${design.name || 'honeycomb design'} order` }
  if (readSavedQuote()) return { href: '/photo/lithophane', what: 'your lithophane' }
  if (savedHoneycombQuote()) return { href: '/photo/honeycomb', what: 'your honeycomb portrait' }
  return null
}

/**
 * The store's front page (docs/04 "Store pages"): what the workshop makes, the designs the Owner picked
 * (Trending), the two made-from-your-photo products, and the rest of the workshop with what is coming.
 */
export default function HomePage() {
  const { data, error, loading, reload } = useApi((signal) => home.get(signal))
  const featured = data?.featured ?? []
  const showcase = data?.showcase ?? []
  const [resume] = useState(underWay)

  return (
    <div className="home">
      {resume && (
        <div className="resume-banner" role="region" aria-label="Your order so far">
          <p>You have {resume.what} under way.</p>
          <Link href={resume.href} className="btn btn-primary">Continue</Link>
        </div>
      )}
      <section className="home-hero" aria-labelledby="home-title">
        <p className="eyebrow">Print. Play. Decor.</p>
        <h1 id="home-title">3D-printed gifts and decor, made one at a time</h1>
        <p className="lead">
          Your photo as a glowing lithophane or a honeycomb portrait for the wall, our own designs, and more from a
          small workshop in Kerala.
        </p>
        <div className="hero-actions">
          <Link href="/photo/lithophane" className="btn btn-primary">Make it from your photo</Link>
          <Link href="/designs" className="btn btn-secondary">Shop ready-made designs</Link>
          <Link href="/shop" className="btn btn-secondary">Ready to ship</Link>
        </div>
      </section>

      {error ? (
        <div className="banner" role="alert">
          <p>{errorMessage(error)}</p>
          <button type="button" className="btn btn-secondary" onClick={reload}>Try again</button>
        </div>
      ) : loading && !data ? (
        <p role="status" className="muted">Loading what is new…</p>
      ) : featured.length > 0 && (
        <section className="home-section" aria-labelledby="trending-title">
          <div className="section-head">
            <h2 id="trending-title">Trending</h2>
            <Link href="/designs" className="section-more">All designs</Link>
          </div>
          <ul className="product-grid" aria-label="Trending designs">
            {featured.map((d) => (
              <li key={`${d.kind}-${d.id}`} className="product-card">
                <Link href={designHref(d)} className="product-link">
                  <span className="product-media">
                    <img src={d.image_url} alt="" loading="lazy" />
                    <span className="chip">
                      {d.kind === 'lithophane' ? 'Lithophane' : HONEYCOMB_CHIP[d.style ?? 'honeycomb']}
                    </span>
                  </span>
                  <span className="product-body">
                    <span className="product-name">{d.name}</span>
                    <span className="product-price">from {formatPrice(d.from_price)}</span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="home-section" aria-labelledby="photo-title">
        <div className="section-head">
          <h2 id="photo-title">From your photo</h2>
        </div>
        <ul className="feature-grid" aria-label="Made from your photo">
          <li className="feature-card feature-litho">
            <Link href="/photo/lithophane" className="feature-link">
              <span className="eyebrow">Lithophane</span>
              <span className="feature-name">A photo that glows</span>
              <span className="feature-text">Printed in white; lit from behind, your picture appears. See it lit before you order.</span>
              <span className="feature-cta">Make a lithophane →</span>
            </Link>
          </li>
          <li className="feature-card feature-honey">
            <Link href="/photo/honeycomb" className="feature-link">
              <span className="eyebrow">Honeycomb portrait</span>
              <span className="feature-name">Your portrait in hexagons</span>
              <span className="feature-text">Three ways: black &amp; white, line art or all black, for the wall or with an optional desk stand.</span>
              <span className="feature-cta">Make a honeycomb portrait →</span>
            </Link>
          </li>
        </ul>
      </section>

      {showcase.length > 0 && (
        <section className="home-section" aria-labelledby="workshop-title">
          <div className="section-head">
            <h2 id="workshop-title">More from the workshop</h2>
          </div>
          <ul className="product-grid" aria-label="More from the workshop">
            {showcase.map((card) => <Showcase key={card.id} card={card} />)}
          </ul>
        </section>
      )}

      <section className="home-section home-how" aria-labelledby="how-title">
        <h2 id="how-title">How it works</h2>
        <ol className="how-steps">
          <li><strong>Choose</strong> a ready-made design, or upload your photo and see it before you order.</li>
          <li><strong>Order</strong> with the price fixed up front; we print it one at a time in Kerala.</li>
          <li><strong>Receive</strong> it carefully packed, with WhatsApp help if anything needs a look.</li>
        </ol>
      </section>
    </div>
  )
}
