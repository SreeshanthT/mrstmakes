import { api, errorMessage } from './api/client'
import type { LithophaneOptions } from './api/types'
import { cm, formatPrice } from './format'
import { useApi } from './useApi'

/** The store shell: brand header, the sizes from the API (the photo builder comes next), footer. */
export default function App() {
  const { data, error, loading, reload } = useApi((signal) =>
    api.get<LithophaneOptions>('/store/lithophane/options/', { signal }),
  )

  return (
    <div className="shell">
      <header className="shell-header">
        <a className="wordmark" href="/">
          Mr. ST Makes
        </a>
        <span className="tagline">Lithophane photo gifts</span>
      </header>
      <main className="shell-main">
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
                <span className="size-name">{size.name}</span>
                <span className="size-dims">
                  {cm(size.width_mm)} × {cm(size.height_mm)} cm
                </span>
                {size.addon_name && <span className="size-addon">With {size.addon_name.toLowerCase()}</span>}
                <span className="size-price">
                  {size.from_price ? `from ${formatPrice(size.from_price)}` : 'Price not available right now'}
                </span>
              </li>
            ))}
          </ul>
        )}
        {data && <p className="muted">Ready to ship in about {data.turnaround_days} days after payment.</p>}
      </main>
      <footer className="shell-footer">© Mr. ST Makes, Kerala</footer>
    </div>
  )
}
