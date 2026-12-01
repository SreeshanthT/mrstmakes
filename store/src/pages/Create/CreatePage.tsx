import type { SizeOption } from '../../api/types'
import { cm, formatPrice } from '../../format'
import PhotoStep from './PhotoStep'

/** Making one lithophane: the chosen size, then the photo (the 3D preview and the price follow). */
export default function CreatePage({ size, onBack }: { size: SizeOption; onBack: () => void }) {
  return (
    <section aria-label="Make your lithophane">
      <button type="button" className="link-button" onClick={onBack}>
        ← All sizes
      </button>
      <h2>
        {size.name} <span className="muted">({cm(size.width_mm)} × {cm(size.height_mm)} cm)</span>
      </h2>
      {size.from_price && <p className="muted">From {formatPrice(size.from_price)}; your photo sets the final price.</p>}
      <PhotoStep size={size} />
    </section>
  )
}
