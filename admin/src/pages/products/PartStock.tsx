import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { PartLot } from '../../api/types'
import { useUser } from '../../auth/AuthContext'
import { can, PERM } from '../../auth/permissions'
import { formatMoney } from '../../format'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'
import { Panel } from '../../ui/Panel'

/** Good parts left over from closed batches, kept for the next batch of this product (docs/05). */
export function PartStock({ productId }: { productId: number }) {
  const user = useUser()
  const lots = useApiData(
    (signal) => api.getAll<PartLot>('/part-stock/', { query: { product: productId, in_stock: 'true' }, signal }),
    [productId],
  )
  const canScrap = can(user, PERM.adjustPartStock)
  const showCost = can(user, PERM.viewCosts)
  const [scrapping, setScrapping] = useState<number | null>(null)
  const [qty, setQty] = useState('1')
  const [reason, setReason] = useState('')
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)

  async function scrap(lotId: number) {
    setBusy(true)
    setError(null)
    try {
      await api.post(`/part-stock/${lotId}/scrap/`, { qty: Number(qty), reason: reason.trim() })
      setScrapping(null)
      setReason('')
      setQty('1')
      lots.reload()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Panel title="Parts stock">
      <ErrorBanner message={lots.error ? formErrorMessage(lots.error) : null} onRetry={lots.reload} />
      <ErrorBanner message={error ? formErrorMessage(error, []) : null} />
      {lots.loading && !lots.data ? (
        <Loading label="Loading parts stock" />
      ) : (lots.data ?? []).length === 0 ? (
        <p className="muted">No leftover parts.</p>
      ) : (
        <ul className="plain-list">
          {(lots.data ?? []).map((lot) => (
            <li key={lot.id}>
              <strong>{lot.on_hand}</strong> {lot.part_name}
              {lot.batch_no && <span className="muted"> from {lot.batch_no}</span>}
              {showCost && lot.unit_cost !== undefined && <span className="muted"> · {formatMoney(lot.unit_cost)} each</span>}{' '}
              {canScrap && scrapping !== lot.id && (
                <button type="button" className="link-button" onClick={() => {
                    setError(null)
                    setScrapping(lot.id)
                  }}>
                  Scrap<span className="visually-hidden"> {lot.part_name} from lot {lot.id}</span>
                </button>
              )}
              {scrapping === lot.id && (
                <span className="action-row" role="group" aria-label={`Scrap lot ${lot.id}`}>
                  <label>
                    How many
                    <input inputMode="numeric" value={qty} onChange={(e) => setQty(e.target.value)} />
                  </label>
                  <label>
                    Why
                    <input value={reason} onChange={(e) => setReason(e.target.value)} />
                  </label>
                  <Button
                    variant="danger"
                    busy={busy}
                    disabled={!reason.trim() || !/^[1-9]\d*$/.test(qty.trim())}
                    onClick={() => void scrap(lot.id)}
                  >
                    Scrap parts
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() => {
                      setError(null)
                      setScrapping(null)
                    }}
                  >
                    Cancel
                  </Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      <p className="muted">Scrapped parts count as waste on the day.</p>
    </Panel>
  )
}
