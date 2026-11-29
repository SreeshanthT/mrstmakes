import { useState } from 'react'
import { api, formErrorMessage } from '../../api/client'
import type { ProductPart, Run } from '../../api/types'
import { useApiData } from '../../hooks/useApiData'
import { Button } from '../../ui/Button'
import { ErrorBanner } from '../../ui/ErrorBanner'
import { Loading } from '../../ui/Loading'

const WAITING_REASONS: Record<string, string> = {
  no_estimate: 'the printer gave no filament estimate for this job',
  no_filament_used: 'the printer reported no filament used',
  spools_not_matched: 'a filament number of the job has no spool',
  spool_too_low: 'a spool has too little filament left for the printer’s figure',
  no_objects: 'the plate’s pieces are not known',
}

/** Why a run waits for a person, and the pick of a part for each object name that matched none. */
export function RunReview({ run, productId, onDone }: { run: Run; productId: number; onDone: () => void }) {
  const report = run.printer_report as { pending_reason?: string; unknown_objects?: string[] }
  const unknown = report.unknown_objects ?? []
  const parts = useApiData(
    (signal) => (unknown.length ? api.get<ProductPart[]>(`/products/${productId}/parts/`, { signal }) : Promise.resolve([])),
    [productId, unknown.length],
  )
  const [picks, setPicks] = useState<Record<string, string>>({})
  const [remember, setRemember] = useState(true)
  const [error, setError] = useState<unknown>(null)
  const [busy, setBusy] = useState(false)
  // only names still waiting: one resolved earlier is not sent again
  const chosen = Object.entries(picks).filter(([name, part]) => part && unknown.includes(name))
  const awaitingEstimate = report.pending_reason === 'no_estimate'

  async function resolve() {
    setBusy(true)
    setError(null)
    try {
      await api.post(`/runs/${run.id}/resolve/`, {
        parts: Object.fromEntries(chosen.map(([name, part]) => [name, Number(part)])),
        remember,
      })
      onDone()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="review" role="group" aria-label={`Review run ${run.id}`}>
      {report.pending_reason && (
        <p>
          Waiting for a person: {WAITING_REASONS[report.pending_reason] ?? report.pending_reason}. Confirm the figures with
          Finish run.
        </p>
      )}
      {unknown.length > 0 && awaitingEstimate && (
        <p className="muted">
          Unknown names: {unknown.join(', ')}. The plate is read again when the printer&apos;s estimate arrives; pick the
          parts then.
        </p>
      )}
      {unknown.length > 0 && !awaitingEstimate && (
        <>
          <p>These object names matched no part. Pick the part for each:</p>
          <ErrorBanner message={formErrorMessage(error, ['parts'])} />
          {parts.loading && !parts.data ? (
            <Loading label="Loading parts" />
          ) : (
            <ul className="plain-list">
              {unknown.map((name) => (
                <li key={name}>
                  <label>
                    {name}{' '}
                    <select value={picks[name] ?? ''} onChange={(e) => setPicks({ ...picks, [name]: e.target.value })}>
                      <option value="">Choose a part</option>
                      {(parts.data ?? [])
                        .filter((p) => p.active)
                        .map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                    </select>
                  </label>
                </li>
              ))}
            </ul>
          )}
          <label className="checkbox">
            <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
            Remember these names for the next plates
          </label>
          <Button busy={busy} disabled={chosen.length === 0} onClick={() => void resolve()}>
            Save parts
          </Button>
        </>
      )}
    </div>
  )
}
