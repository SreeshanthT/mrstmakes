import type { FrameOrientation } from '../../api/types'

const points = (poly: [number, number][]) => poly.map(([x, y]) => `${x},${y}`).join(' ')

/** The middle of the picture area: where a two-panel piece is cut (the engine cuts at half the art). */
function cutLine(o: FrameOrientation) {
  const xs = o.art_poly.map(([x]) => x)
  const ys = o.art_poly.map(([, y]) => y)
  const [ox, oy] = o.origin
  const [ow, oh] = o.outer_mm
  if (o.split === 'h') {
    const y = (Math.min(...ys) + Math.max(...ys)) / 2
    return { x1: ox, y1: y, x2: ox + ow, y2: y }
  }
  const x = (Math.min(...xs) + Math.max(...xs)) / 2
  return { x1: x, y1: oy, x2: x, y2: oy + oh }
}

/**
 * One orientation of a frame size, drawn to scale from the API's polygons (mm, y down): the frame in black, the
 * picture area in white, and the cut line when it prints as two panels.
 */
export default function FrameDrawing({ orientation: o, name }: { orientation: FrameOrientation; name: string }) {
  const [ox, oy] = o.origin
  const [ow, oh] = o.outer_mm
  const pad = 4
  const size = `${Math.round(ow)} × ${Math.round(oh)} mm`
  const label = `${name}, ${o.orient}: ${size}${o.panels === 2 ? ', two panels' : ''}`
  const cut = o.panels === 2 ? cutLine(o) : null
  return (
    <figure className="frame-drawing">
      <svg
        role="img"
        aria-label={label}
        viewBox={`${ox - pad} ${oy - pad} ${ow + 2 * pad} ${oh + 2 * pad}`}
        width={Math.max(48, ow / 3)}
        height={Math.max(48, oh / 3)}
      >
        <polygon points={points(o.outer_poly)} fill="#1a1a1a" />
        <polygon points={points(o.art_poly)} fill="#ffffff" />
        {cut && <line {...cut} stroke="#d33" strokeWidth={2} strokeDasharray="6 4" />}
      </svg>
      <figcaption>
        {o.orient} · {size}
        {o.panels === 2 && ' · two panels'}
      </figcaption>
    </figure>
  )
}
