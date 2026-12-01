import { lazy, Suspense, useState } from 'react'
import type { SizeOption } from '../../api/types'
import { cm, formatPrice } from '../../format'
import PreviewBoundary from '../../preview/PreviewBoundary'
import PhotoStep, { type PhotoResult } from './PhotoStep'

// three.js is large: it loads only once there is a model to show, so the size list stays quick
const PreviewCanvas = lazy(() => import('../../preview/PreviewCanvas'))

/** Making one lithophane: the chosen size, the photo, then the 3D preview (the price follows). */
export default function CreatePage({ size, onBack }: { size: SizeOption; onBack: () => void }) {
  const [result, setResult] = useState<PhotoResult | null>(null)
  return (
    <section aria-label="Make your lithophane">
      <button type="button" className="link-button" onClick={onBack}>
        ← All sizes
      </button>
      <h2>
        {size.name} <span className="muted">({cm(size.width_mm)} × {cm(size.height_mm)} cm)</span>
      </h2>
      {size.from_price && <p className="muted">From {formatPrice(size.from_price)}; your photo sets the final price.</p>}
      <div className="create-grid">
        <PhotoStep size={size} onModel={setResult} />
        {result && (
          <PreviewBoundary>
          <Suspense fallback={<p role="status">Loading the 3D preview…</p>}>
            <PreviewCanvas
              grid={result.model}
              widthMm={result.params.widthMm}
              heightMm={result.params.heightMm}
              minMm={result.params.minMm}
            />
          </Suspense>
          </PreviewBoundary>
        )}
      </div>
    </section>
  )
}
