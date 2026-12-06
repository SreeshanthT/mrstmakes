import { lazy, Suspense, useState } from 'react'
import type { SizeOption } from '../../api/types'
import { cm, formatPrice } from '../../format'
import PreviewBoundary from '../../preview/PreviewBoundary'
import EstimatePanel from './EstimatePanel'
import PhotoStep, { type PhotoResult } from './PhotoStep'
import QuoteStep from './QuoteStep'
import { saveQuote } from './quoteSession'
import SizePicker from './SizePicker'

// three.js is large: it loads only once there is a model to show, so the size list stays quick
const PreviewCanvas = lazy(() => import('../../preview/PreviewCanvas'))

/** Making one lithophane: size, photo, the 3D preview and the instant price. */
export default function CreatePage({
  sizes,
  initial,
  onBack,
}: {
  sizes: SizeOption[]
  initial: SizeOption
  onBack: () => void
}) {
  const [size, setSize] = useState(initial)
  const [result, setResult] = useState<PhotoResult | null>(null)
  const [version, setVersion] = useState(0)
  // a new photo, crop or setting is a new model: any quote for the old one no longer applies
  const onModel = (r: PhotoResult) => {
    setResult(r)
    setVersion((v) => v + 1)
    saveQuote(null)
  }
  // right after a size change the last model is still the old size's: never price it against the new one
  const current = result && result.model.sizeId === size.id ? result : null
  return (
    <section aria-label="Make your lithophane">
      <button type="button" className="link-button" onClick={onBack}>
        ← All sizes
      </button>
      <h2>
        {size.name} <span className="muted">({cm(size.width_mm)} × {cm(size.height_mm)} cm)</span>
      </h2>
      {size.from_price && <p className="muted">From {formatPrice(size.from_price)}; your photo sets the final price.</p>}
      {sizes.length > 1 && <SizePicker sizes={sizes} value={size} onChange={setSize} />}
      <div className="create-grid">
        <PhotoStep size={size} onModel={onModel} />
        {result && (
          <div className="create-side">
            <PreviewBoundary>
              <Suspense fallback={<p role="status">Loading the 3D preview…</p>}>
                <PreviewCanvas
                  grid={result.model}
                  widthMm={result.model.params.widthMm}
                  heightMm={result.model.params.heightMm}
                  minMm={result.model.params.minMm}
                />
              </Suspense>
            </PreviewBoundary>
            {/* a new panel per size: the old size's price never shows under the new one */}
            <EstimatePanel key={size.id} size={size} stats={current ? current.model.stats : null} />
            {current && <QuoteStep key={`${size.id}:${version}`} size={size} model={current.model} />}
          </div>
        )}
      </div>
    </section>
  )
}
