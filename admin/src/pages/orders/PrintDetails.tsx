import type { OrderItem, OrderItemPrint } from '../../api/types'
import { formatMoney } from '../../format'

const STYLES: Record<string, string> = { honeycomb: 'Honeycomb', duo: 'Black & white', line: 'Line art' }

/** "price_steps" keys as words, e.g. printer_wear -> Printer wear, frame_print -> Frame print. */
const WORDS: Record<string, string> = {
  suggested_price: 'Price', gst_on_commission: 'GST on commission', store_gst: 'Store GST',
  full_unit_cost: 'Unit cost (the lines above)',
}
const label = (key: string) => WORDS[key] ?? key.charAt(0).toUpperCase() + key.slice(1).replace(/_/g, ' ')

/** 125 -> "2 h 5 min" */
function duration(minutes: number) {
  const h = Math.floor(minutes / 60)
  return h ? `${h} h ${minutes % 60} min` : `${minutes} min`
}

function What({ p }: { p: OrderItemPrint }) {
  const kind = p.kind === 'lithophane' ? 'Lithophane' : `Honeycomb${p.style ? `, ${STYLES[p.style] ?? p.style}` : ''}`
  return (
    <>
      {kind} · {p.size}
      {p.panels > 1 && ` · ${p.panels} panels`}
    </>
  )
}

/**
 * Each made-to-order line's print (#334): filament and print time from its slice, the profile versions it was
 * sliced with, and for the Owner the price steps it was sold at (saved when it was priced).
 */
export default function PrintDetails({ items }: { items: OrderItem[] }) {
  const lines = items.filter((i): i is OrderItem & { print: OrderItemPrint } => !!i.print)
  if (lines.length === 0) return null
  return (
    <section className="panel" aria-label="Print details">
      <h2>Print details</h2>
      {lines.map((item) => {
        const p = item.print
        const steps = p.price_steps ? Object.entries(p.price_steps) : null
        const suggested = p.price_steps?.suggested_price
        return (
          <article key={item.id} className="print-detail" aria-label={`Print of ${item.sku}`}>
            <h3>
              {item.sku} · <What p={p} />
            </h3>
            <dl className="print-facts">
              <dt>Filament</dt>
              <dd>{Number(p.grams).toLocaleString('en-IN')} g</dd>
              <dt>Print time</dt>
              <dd>{duration(p.minutes)}</dd>
              <dt>Profiles</dt>
              <dd>{p.profiles.length ? p.profiles.map((v) => `${v.name} v${v.number}`).join(', ') : '—'}</dd>
            </dl>
            {p.sold_at !== undefined && (
              steps ? (
                <table className="bom-table">
                  <caption>Price breakdown, as priced</caption>
                  <tbody>
                    {steps.map(([key, value]) => (
                      // the unit cost is a subtotal of the cost lines above it, marked so it is not added twice
                      <tr key={key} className={key === 'full_unit_cost' || key === 'suggested_price' ? 'subtotal' : undefined}>
                        <th scope="row">{label(key)}</th>
                        <td className="num">{formatMoney(value)}</td>
                      </tr>
                    ))}
                    {suggested !== undefined && Number(suggested) !== Number(p.sold_at) && (
                      <tr>
                        <th scope="row">Sold at (your own price)</th>
                        <td className="num">{formatMoney(p.sold_at)}</td>
                      </tr>
                    )}
                  </tbody>
                </table>
              ) : (
                <p className="muted">Sold at {formatMoney(p.sold_at)}; priced before the breakdown was kept.</p>
              )
            )}
          </article>
        )
      })}
    </section>
  )
}
