import { useState } from 'react'
import { api, fieldErrors, formErrorMessage } from '../../api/client'
import type { Batch, BatchSummaryData, Lot, PartLot } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Field } from '../../ui/Field'
import { Loading } from '../../ui/Loading'
import { batchUnitKind } from './units'

interface CloseAnswer {
  batch: Batch
  lot: Lot | null
  part_lots: PartLot[]
}

/**
 * How far a batch printed in runs has got (docs/04 step 5): per part what is needed, good, still to
 * print and in parts stock, and the complete products. With QC rights it is closed here (step 6).
 */
export function BatchSummary({
  batch,
  version,
  onClosed,
}: {
  batch: Batch
  version: number
  onClosed: (b: Batch, message: string) => void
}) {
  const user = useUser()
  const summary = useApiData(
    (signal) => api.get<BatchSummaryData>(`/batches/${batch.id}/summary/`, { signal }),
    [batch.id, version],
  )
  const [useStock, setUseStock] = useState(true)
  const [location, setLocation] = useState('')
  const [confirming, setConfirming] = useState(false)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  const s = summary.data
  const lithophane = batchUnitKind(batch) !== null // checked unit by unit
  const runs = batch.runs ?? []
  // close_batch refuses while a run prints, waits for a person or waits for QC, and before any run is QC'd
  const runsOpen = runs.some((r) => r.status === 'printing' || r.status === 'needs_review' || r.status === 'printed')
  const anyQcDone = runs.some((r) => r.status === 'qc_done')
  const mayClose = can(user, PERM.qcBatch) && batch.status === 'in_progress' && !lithophane
  const canClose = mayClose && !runsOpen && anyQcDone
  const hasParts = !!s && s.parts.some((r) => r.part !== null)
  const complete = s ? (useStock ? s.complete_with_part_stock : s.complete_products) : 0

  async function close() {
    setBusy(true)
    setError(null)
    try {
      const answer = await api.post<CloseAnswer>(`/batches/${batch.id}/close/`, { use_part_stock: useStock, location: location.trim() })
      const left = answer.part_lots.map((p) => `${p.on_hand} ${p.part_name}`).join(', ')
      onClosed(
        answer.batch,
        `Batch closed: ${answer.lot ? `${answer.lot.on_hand} products added to stock` : 'no complete product'}` +
          (left ? `; to parts stock: ${left}.` : '.'),
      )
    } catch (err) {
      setError(err)
      setConfirming(false)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel" aria-label="Summary">
      <h2>Summary</h2>
      <ErrorBanner message={summary.error ? formErrorMessage(summary.error) : null} onRetry={summary.reload} />
      {summary.loading && !s ? (
        <Loading label="Loading the summary" />
      ) : s ? (
        <>
          <table className="table compact">
            <caption className="visually-hidden">Parts of this batch</caption>
            <thead>
              <tr>
                <th>Part</th>
                <th className="right">Needed</th>
                <th className="right">Printed</th>
                <th className="right">Good</th>
                <th className="right">Rejected</th>
                <th className="right">Awaiting QC</th>
                <th className="right">In parts stock</th>
                <th className="right">Still to print</th>
              </tr>
            </thead>
            <tbody>
              {s.parts.map((r) => (
                <tr key={r.part ?? 'whole'}>
                  <td>
                    {r.name}
                    {r.qty_per_product > 1 && <span className="muted"> ×{r.qty_per_product}</span>}
                  </td>
                  <td className="right">{r.needed}</td>
                  <td className="right">{r.printed}</td>
                  <td className="right">{r.good}</td>
                  <td className="right">{r.rejected}</td>
                  <td className="right">{r.awaiting_qc}</td>
                  <td className="right">{r.in_part_stock}</td>
                  <td className="right">
                    <strong>{r.to_print}</strong>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p>
            Complete products: <strong>{s.complete_products}</strong> of {s.target}
            {s.complete_with_part_stock > s.complete_products && (
              <span className="muted"> ({s.complete_with_part_stock} with parts stock)</span>
            )}
          </p>
        </>
      ) : null}
      {mayClose && s && !canClose && (
        <p className="muted">
          {runsOpen ? 'The batch can close once every run is finished and QC’d.' : 'The batch can close once a run is QC’d.'}
        </p>
      )}
      {canClose && s && (
        <div className="close-batch">
          <ErrorBanner message={formErrorMessage(error, ['location'])} />
          <label className="checkbox">
            <input type="checkbox" checked={useStock} onChange={(e) => setUseStock(e.target.checked)} />
            Use parts stock to complete more products
          </label>
          <Field label="Shelf location" hint="Where the products are kept, e.g. Shelf A2" errors={fieldErrors(error, 'location')}>
            <input value={location} maxLength={60} onChange={(e) => setLocation(e.target.value)} />
          </Field>
          {confirming ? (
            <div className="action-row">
              <span>
                Close the batch: {complete} complete {complete === 1 ? 'product goes' : 'products go'} to stock
                {hasParts ? ', and the good parts left over go to parts stock' : ''}. This cannot be undone.
              </span>
              <Button busy={busy} onClick={() => void close()}>
                Yes, close batch
              </Button>
              <Button variant="secondary" onClick={() => setConfirming(false)}>
                Not yet
              </Button>
            </div>
          ) : (
            <Button onClick={() => setConfirming(true)}>Close batch</Button>
          )}
        </div>
      )}
    </section>
  )
}
