import { useState } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Product, WasteReport } from '../../api/types'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { PageHeader, Panel } from '../../ui/Panel'

function firstOfMonth(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-01`
}

function today(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** What went to waste, in money, for a period (docs/06 GET /reports/waste/). */
export default function WastePage() {
  const [from, setFrom] = useState(firstOfMonth)
  const [to, setTo] = useState(today)
  const [product, setProduct] = useState('')
  const products = useApiData((signal) => api.getAll<Product>('/products/', { signal }))
  const report = useApiData(
    (signal) =>
      api.get<WasteReport>('/reports/waste/', { query: { from, to, product: product || undefined }, signal }),
    [from, to, product],
  )
  const r = report.data

  return (
    <section>
      <PageHeader title="Waste" />
      <div className="form-grid">
        <Field label="From" errors={fieldErrors(report.error, 'from')}>
          <input type="date" value={from} max={to} onChange={(e) => setFrom(e.target.value)} />
        </Field>
        <Field label="To" errors={fieldErrors(report.error, 'to')}>
          <input type="date" value={to} min={from} onChange={(e) => setTo(e.target.value)} />
        </Field>
        <Field label="Product">
          <select value={product} onChange={(e) => setProduct(e.target.value)}>
            <option value="">All products</option>
            {(products.data ?? []).map((p) => (
              <option key={p.id} value={p.id}>
                {p.sku} · {p.name}
              </option>
            ))}
          </select>
        </Field>
      </div>
      <ErrorBanner message={products.error ? formErrorMessage(products.error) : null} onRetry={products.reload} />
      <ErrorBanner message={report.error ? formErrorMessage(report.error, ['from', 'to']) : null} onRetry={report.reload} />
      {report.loading && !r ? (
        <Loading label="Loading the waste report" />
      ) : r ? (
        <>
          <p className="waste-total">
            Waste <strong>{formatMoney(r.total)}</strong> of {formatMoney(r.print_cost)} printed ({r.share_pct}%)
          </p>
          <Panel title="By part">
            {r.parts.length === 0 ? (
              <p className="muted">Nothing rejected, skipped or scrapped in this period.</p>
            ) : (
              <table className="table">
                <caption className="visually-hidden">Waste by part</caption>
                <thead>
                  <tr>
                    <th>Product</th>
                    <th>Part</th>
                    <th className="right">Rejected</th>
                    <th className="right">Skipped</th>
                    <th className="right">Scrapped</th>
                    <th className="right">Waste</th>
                  </tr>
                </thead>
                <tbody>
                  {r.parts.map((p) => (
                    <tr key={`${p.product}-${p.part ?? p.name}`}>
                      <td>{p.sku}</td>
                      <td>
                        {p.name}
                        {p.unmatched && <span className="muted"> (no part yet)</span>}
                      </td>
                      <td className="right">
                        {p.rejected} <span className="muted">{formatMoney(p.rejected_cost)}</span>
                      </td>
                      <td className="right">
                        {p.skipped} <span className="muted">{formatMoney(p.skipped_cost)}</span>
                      </td>
                      <td className="right">
                        {p.scrapped} <span className="muted">{formatMoney(p.scrapped_cost)}</span>
                      </td>
                      <td className="right">
                        <strong>{formatMoney(p.total)}</strong>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>
          {r.failed_runs.length > 0 && (
            <Panel title="Failed and stopped prints">
              <ul className="plain-list">
                {r.failed_runs.map((f) => (
                  <li key={f.product}>
                    {f.sku}: {f.failed_runs} {f.failed_runs === 1 ? 'print' : 'prints'}, {formatMoney(f.failed_cost)}
                  </li>
                ))}
              </ul>
            </Panel>
          )}
        </>
      ) : null}
    </section>
  )
}
