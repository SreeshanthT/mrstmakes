import { api, formErrorMessage } from '../../api/client'
import type { BatchCost } from '../../api/types'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'

/** Owner only: the batch's cost snapshot. Rendered only for the Owner, so Production never calls it. */
export function CostPanel({ batchId, version }: { batchId: number; version: number }) {
  const cost = useApiData((signal) => api.get<BatchCost>(`/batches/${batchId}/cost/`, { signal }), [batchId, version])
  return (
    <section className="panel" aria-label="Cost">
      <h2>Cost</h2>
      <ErrorBanner message={cost.error ? formErrorMessage(cost.error) : null} onRetry={cost.reload} />
      {cost.loading && !cost.data ? (
        <Loading label="Loading cost" />
      ) : cost.data ? (
        <dl className="facts facts-compact">
          <div>
            <dt>Filament</dt>
            <dd>{formatMoney(cost.data.filament_cost)}</dd>
          </div>
          <div>
            <dt>Electricity</dt>
            <dd>{formatMoney(cost.data.electricity_cost)}</dd>
          </div>
          <div>
            <dt>Printer wear</dt>
            <dd>{formatMoney(cost.data.wear_cost)}</dd>
          </div>
          <div>
            <dt>Batch cost</dt>
            <dd>
              <strong>{formatMoney(cost.data.batch_cost)}</strong>
            </dd>
          </div>
          {cost.data.waste != null && (
            <div>
              <dt>Waste</dt>
              <dd>{formatMoney(cost.data.waste)}</dd>
            </div>
          )}
          {cost.data.product_cost != null && (
            <div>
              <dt>Product cost</dt>
              <dd>{formatMoney(cost.data.product_cost)}</dd>
            </div>
          )}
          {cost.data.waste_per_product != null && (
            <div>
              <dt>Waste per product</dt>
              <dd>{formatMoney(cost.data.waste_per_product)}</dd>
            </div>
          )}
          <div>
            <dt>Per good unit</dt>
            <dd>
              <strong>{cost.data.cost_per_good_unit ? formatMoney(cost.data.cost_per_good_unit) : 'After QC'}</strong>
            </dd>
          </div>
        </dl>
      ) : null}
      <p className="muted">Costs are fixed when the batch ends: filament from the spools, electricity and wear from the print time.</p>
    </section>
  )
}
