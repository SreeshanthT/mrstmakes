import { useEffect, useId, useRef, useState } from 'react'
import { Link } from 'react-router'
import type { Dashboard, InsightProduct, SalesDay } from '../../api/types'
import { formatDateTime, formatMoney } from '../../format'

const PERIODS = [7, 30, 90] as const

const KINDS: Record<string, string> = { stocked: 'From stock', lithophane: 'Lithophane', honeycomb: 'Honeycomb' }
const CHANNELS: Record<string, string> = { website: 'Website', whatsapp: 'WhatsApp', amazon: 'Amazon', flipkart: 'Flipkart' }

/** ₹ without paise for tiles and axes: 1,284 / 12.9K / 4.2L. */
function compactMoney(value: number): string {
  if (value >= 100_000) return `₹${(value / 100_000).toFixed(value >= 1_000_000 ? 0 : 1)}L`
  if (value >= 10_000) return `₹${(value / 1000).toFixed(0)}K`
  return `₹${Math.round(value).toLocaleString('en-IN')}`
}

/** Change against the previous period, or null when there was nothing before. */
function change(now: number, before: number): number | null {
  return before > 0 ? ((now - before) / before) * 100 : null
}

function Tile({ label, value, delta, note }: { label: string; value: string; delta?: number | null; note?: string }) {
  return (
    <div className="stat-tile">
      <p className="stat-label">{label}</p>
      <p className="stat-value">{value}</p>
      {delta !== undefined && delta !== null && (
        <p className={`stat-delta ${delta >= 0 ? 'up' : 'down'}`}>
          <span aria-hidden="true">{delta >= 0 ? '▲' : '▼'}</span> {Math.abs(delta).toFixed(Math.abs(delta) < 10 ? 1 : 0)}%{' '}
          <span className="muted">vs previous period</span>
        </p>
      )}
      {note && <p className="muted stat-note">{note}</p>}
    </div>
  )
}

/** A clean axis top: 1, 2 or 5 times a power of ten, at or above the largest value. */
function niceMax(max: number): number {
  if (max <= 0) return 1
  const power = 10 ** Math.floor(Math.log10(max))
  const step = [1, 2, 5, 10].find((m) => m * power >= max) ?? 10
  return step * power
}

/** The element's width in CSS pixels, so the chart draws at its real size (text and bars never scale). */
function useWidth(fallback: number) {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(fallback)
  useEffect(() => {
    const el = ref.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const watch = new ResizeObserver(([entry]) => setWidth(Math.max(240, Math.round(entry.contentRect.width))))
    watch.observe(el)
    return () => watch.disconnect()
  }, [])
  return { ref, width }
}

/**
 * Revenue per day: one series of columns (4px rounded tops, square at the baseline, at most 24px wide), a hairline
 * grid, a hover tooltip with the day's orders, and the same figures as a table for screen readers.
 */
export function DailyRevenue({ days }: { days: SalesDay[] }) {
  const [hover, setHover] = useState<number | null>(null)
  const id = useId()
  const { ref, width: W } = useWidth(640)
  const H = 200, left = 56, bottom = 24, top = 8
  const values = days.map((d) => Number(d.revenue))
  const max = niceMax(Math.max(...values, 0))
  const band = (W - left) / days.length
  const bar = Math.min(24, Math.max(2, band - 2))
  const y = (v: number) => top + (H - top - bottom) * (1 - v / max)
  const ticks = [0, max / 2, max]
  // a date label every few days, as many as fit
  const labelEvery = Math.max(1, Math.ceil(days.length / Math.max(2, Math.floor((W - left) / 64))))
  const shown = hover === null ? null : days[hover]
  if (values.every((v) => v === 0)) return <p className="muted">No sales in this period.</p>

  return (
    <div className="viz">
      <div className="viz-plot" ref={ref}>
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby={`${id}-t`} onMouseLeave={() => setHover(null)}>
          <title id={`${id}-t`}>Revenue per day; the table below has each day</title>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={left} x2={W} y1={y(t)} y2={y(t)} className={t === 0 ? 'viz-axis' : 'viz-grid'} />
              <text x={left - 6} y={y(t) + 4} textAnchor="end" className="viz-tick">{compactMoney(t)}</text>
            </g>
          ))}
          {days.map((d, i) => {
            const v = values[i]
            const x = left + i * band + (band - bar) / 2
            const h = y(0) - y(v)
            const r = Math.min(4, h, bar / 2)
            return (
              <g key={d.date} onMouseEnter={() => setHover(i)}>
                {/* the hit target is the whole day's band, bigger than the mark */}
                <rect x={left + i * band} y={top} width={band} height={H - top - bottom} fill="transparent" />
                {v > 0 && (
                  <path className={hover === i ? 'viz-bar viz-bar-on' : 'viz-bar'}
                    d={`M${x},${y(0)} V${y(v) + r} Q${x},${y(v)} ${x + r},${y(v)} H${x + bar - r} Q${x + bar},${y(v)} ${x + bar},${y(v) + r} V${y(0)} Z`} />
                )}
                {i % labelEvery === 0 && (
                  <text x={left + i * band + band / 2} y={H - 6} textAnchor="middle" className="viz-tick">
                    {d.date.slice(8)}/{d.date.slice(5, 7)}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
        {shown && hover !== null && (
          <div className="viz-tip" role="status" style={{ left: `${Math.min(88, Math.max(12, ((left + hover * band + band / 2) / W) * 100))}%` }}>
            <strong>{shown.date}</strong>
            <span>{formatMoney(shown.revenue)}</span>
            <span className="muted">{shown.orders} {shown.orders === 1 ? 'order' : 'orders'}</span>
          </div>
        )}
      </div>
      <details className="viz-table">
        <summary>Show as a table</summary>
        <table className="table">
          <caption className="visually-hidden">Revenue per day</caption>
          <thead><tr><th scope="col">Day</th><th scope="col" className="num">Orders</th><th scope="col" className="num">Revenue</th></tr></thead>
          <tbody>
            {days.map((d) => (
              <tr key={d.date}><td>{d.date}</td><td className="num">{d.orders}</td><td className="num">{formatMoney(d.revenue)}</td></tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  )
}

/** One series of horizontal bars with the value at each tip: channels or kinds, largest first. */
export function BarList({ label, rows }: { label: string; rows: { name: string; value: number; text: string; hint: string }[] }) {
  const max = Math.max(...rows.map((r) => r.value), 0) || 1
  if (rows.length === 0) return <p className="muted">No sales in this period.</p>
  return (
    <ul className="viz-bars" aria-label={label}>
      {rows.map((r) => (
        <li key={r.name} title={r.hint}>
          <span className="viz-bars-name">{r.name}</span>
          <span className="viz-bars-track">
            <span className="viz-bars-fill" style={{ width: `${(r.value / max) * 100}%` }} />
          </span>
          <span className="viz-bars-value">{r.text}</span>
        </li>
      ))}
    </ul>
  )
}

/** Products to act on; "Plan a batch" only where printing more is the answer and the role may plan. */
function ProductRows({ rows, empty, count, plan }: { rows: InsightProduct[]; empty: string; count: number; plan: boolean }) {
  if (rows.length === 0) return <p className="muted">{empty}</p>
  return (
    <>
      <ul className="plain-list">
        {rows.map((r) => (
          <li key={r.product}>
            <Link to={`/stock/${r.product}`}>{r.sku}</Link> {r.name}
            {r.in_shop && <span className="badge">In shop</span>}{' '}
            {plan && <Link className="muted" to={`/batches/new?product=${r.product}`}>Plan a batch</Link>}
          </li>
        ))}
      </ul>
      {count > rows.length && <p className="muted">And {count - rows.length} more.</p>}
    </>
  )
}

/** The period's sales, stock to act on, margin and pending work (#354), by what the API answered for this role. */
export default function Insights({ d, days, onDays, canPlan }: {
  d: Dashboard
  days: number
  onDays: (n: number) => void
  canPlan: boolean
}) {
  const { sales, stock, margin, pending } = d
  if (!sales && !stock && !margin && !pending) return null
  const revenue = Number(sales?.period.revenue ?? 0)

  return (
    <section className="insights" aria-label="Sales and stock">
      <div className="insights-head">
        <h2>Sales and stock</h2>
        <div className="segmented" role="group" aria-label="Period">
          {PERIODS.map((n) => (
            <button key={n} type="button" aria-pressed={n === days} onClick={() => onDays(n)}>
              {n} days
            </button>
          ))}
        </div>
      </div>
      <div className="stat-tiles">
        {sales && (
          <>
            <Tile label="Today" value={compactMoney(Number(sales.today.revenue))}
              note={`${sales.today.orders} ${sales.today.orders === 1 ? 'order' : 'orders'}`} />
            <Tile label={`Revenue, last ${days} days`} value={compactMoney(revenue)}
              delta={change(revenue, Number(sales.previous.revenue))} />
            <Tile label="Orders" value={String(sales.period.orders)} delta={change(sales.period.orders, sales.previous.orders)}
              note={`${sales.period.units} pieces`} />
          </>
        )}
        {stock && <Tile label="Out of stock" value={String(stock.out_of_stock.count)} note="stocked products at 0" />}
        {margin && (
          <Tile label="Gross margin" value={margin.margin_pct === null ? '—' : `${margin.margin_pct}%`}
            note={margin.costed_pct === null ? 'nothing shipped yet' : `on the ${margin.costed_pct}% shipped and costed`} />
        )}
      </div>

      <div className="cards">
        {sales && (
          <section className="card card-wide" aria-label="Revenue per day">
            <h2>Revenue per day</h2>
            <p className="muted">Orders that went ahead (not new, cancelled or returned), GST and shipping included.</p>
            <DailyRevenue days={sales.daily} />
          </section>
        )}
        {sales && (
          <section className="card" aria-label="By channel">
            <h2>By channel</h2>
            <BarList label="Revenue by channel" rows={sales.by_channel.map((c) => ({
              name: CHANNELS[c.channel] ?? c.channel, value: Number(c.revenue), text: compactMoney(Number(c.revenue)),
              hint: `${c.orders} orders, ${formatMoney(c.revenue)}`,
            }))} />
          </section>
        )}
        {sales && (
          <section className="card" aria-label="By kind">
            <h2>By kind</h2>
            <BarList label="Items by kind" rows={sales.by_kind.map((k) => ({
              name: KINDS[k.kind] ?? k.kind, value: Number(k.value), text: compactMoney(Number(k.value)),
              hint: `${k.units} pieces, ${formatMoney(k.value)} before GST`,
            }))} />
            <p className="muted">Items' value before GST and shipping.</p>
          </section>
        )}
        {sales && (
          <section className="card" aria-label="Top products">
            <h2>Top products</h2>
            {sales.top_products.length === 0 ? <p className="muted">No sales in this period.</p> : (
              <ol className="plain-list">
                {sales.top_products.map((t) => (
                  <li key={t.product}><strong>{t.units}</strong> × {t.name} <span className="muted">{t.sku} · {formatMoney(t.value)}</span></li>
                ))}
              </ol>
            )}
          </section>
        )}
        {stock && (
          <section className="card" aria-label="Out of stock">
            <h2>Out of stock</h2>
            <ProductRows rows={stock.out_of_stock.rows} count={stock.out_of_stock.count} empty="Nothing is out of stock."
              plan={canPlan} />
          </section>
        )}
        {stock && (
          <section className="card" aria-label="Never stocked">
            <h2>Never stocked</h2>
            <ProductRows rows={stock.never_stocked.rows} count={stock.never_stocked.count} empty="Every product has had stock."
              plan={canPlan} />
          </section>
        )}
        {stock && (
          <section className="card" aria-label="Not selling">
            <h2>In stock, not selling</h2>
            <p className="muted">No sale in the last {days} days.</p>
            <ProductRows rows={stock.not_selling.rows} count={stock.not_selling.count} empty="Everything in stock sold."
              plan={false} />
          </section>
        )}
        {margin && (
          <section className="card" aria-label="Margin">
            <h2>Margin, last {days} days</h2>
            <dl className="facts facts-compact">
              <div><dt>Items sold (before GST)</dt><dd>{formatMoney(margin.value)}</dd></div>
              <div><dt>Shipped and costed</dt><dd>{formatMoney(margin.costed_value)}</dd></div>
              <div><dt>Cost of goods</dt><dd>{formatMoney(margin.cost)}</dd></div>
              <div><dt>Gross margin</dt><dd>{formatMoney(margin.gross_margin)}</dd></div>
              <div><dt>Waste</dt><dd>{formatMoney(margin.waste)}{margin.waste_share_pct !== null && ` (${margin.waste_share_pct}% of print cost)`}</dd></div>
            </dl>
            <p className="muted">The cost of an item is known once it ships; made-to-order pieces are costed from their units.</p>
          </section>
        )}
        {pending && (
          <section className="card" aria-label="Waiting">
            <h2>Waiting</h2>
            <ul className="plain-list">
              <li>
                <Link to="/orders?status=new"><strong>{pending.unpaid.count}</strong> waiting for online payment</Link>
                {pending.unpaid.oldest && <span className="muted"> · oldest {formatDateTime(pending.unpaid.oldest)}</span>}
              </li>
              <li>
                <Link to="/orders?status=new"><strong>{pending.to_collect.count}</strong> to collect payment (offline)</Link>
                {pending.to_collect.oldest && <span className="muted"> · oldest {formatDateTime(pending.to_collect.oldest)}</span>}
              </li>
              <li>
                <Link to="/orders?status=new"><strong>{pending.to_confirm.count}</strong> to confirm</Link>
                {pending.to_confirm.oldest && <span className="muted"> · oldest {formatDateTime(pending.to_confirm.oldest)}</span>}
              </li>
              {pending.lithophane_units && (
                <li><Link to="/lithophane">Lithophane units</Link>: {Object.entries(pending.lithophane_units).map(([s, n]) => `${n} ${s.replace(/_/g, ' ')}`).join(', ') || 'none open'}</li>
              )}
              {pending.honeycomb_units && (
                <li><Link to="/honeycomb">Honeycomb pieces</Link>: {Object.entries(pending.honeycomb_units).map(([s, n]) => `${n} ${s.replace(/_/g, ' ')}`).join(', ') || 'none open'}</li>
              )}
            </ul>
          </section>
        )}
      </div>
    </section>
  )
}
