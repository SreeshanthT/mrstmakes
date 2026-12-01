import { useEffect, useRef, useState } from 'react'
import { ApiError, api } from '../../api/client'
import type { Estimate, SizeOption } from '../../api/types'
import { formatPrice } from '../../format'
import type { Stats } from '../../heightmap/geometry'
import { DEBOUNCE_MS, estimateProblem, RETRY_AFTER_THROTTLE_MS } from './estimate'

type State =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'ready'; estimate: Estimate }
  | { kind: 'error'; message: string }

/**
 * The instant price: as the model changes, ask the shop for a price for its volume and detail (docs/06,
 * "estimate"), at most once per pause in the changes. The final price comes from slicing the real model.
 */
export default function EstimatePanel({ size, stats }: { size: SizeOption; stats: Stats | null }) {
  const [state, setState] = useState<State>({ kind: 'idle' })
  const [round, setRound] = useState(0) // bumped to retry after a throttle
  const retry = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => () => {
    if (retry.current) clearTimeout(retry.current)
  }, [])

  useEffect(() => {
    if (!stats) return
    const controller = new AbortController()
    if (retry.current) clearTimeout(retry.current) // newer figures replace a pending retry
    const timer = setTimeout(async () => {
      setState((s) => (s.kind === 'ready' ? s : { kind: 'loading' }))
      try {
        const estimate = await api.post<Estimate>(
          '/store/lithophane/estimate/',
          { size: size.id, volume_mm3: stats.volume_mm3, detail_mm: stats.detail_mm },
          { signal: controller.signal },
        )
        setState({ kind: 'ready', estimate })
      } catch (err) {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setState({ kind: 'error', message: estimateProblem(err) })
        if (err instanceof ApiError && err.status === 429) {
          retry.current = setTimeout(() => setRound((r) => r + 1), RETRY_AFTER_THROTTLE_MS)
        }
      }
    }, DEBOUNCE_MS)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [size.id, stats, round])

  if (!stats) return null
  return (
    <section className="estimate" aria-label="Price" aria-live="polite">
      {state.kind === 'ready' && (
        <>
          <p className="estimate-price">
            <span className="estimate-label">Estimated</span> {formatPrice(state.estimate.price)}
          </p>
          <p className="muted">
            Ready to ship in about {state.estimate.eta_days} {state.estimate.eta_days === 1 ? 'day' : 'days'} after
            payment. The final price comes from
            slicing your actual model, in about a minute.
          </p>
        </>
      )}
      {state.kind === 'loading' && <p className="muted">Working out the price…</p>}
      {state.kind === 'error' && (
        <p className="problem" role="alert">
          {state.message}
        </p>
      )}
    </section>
  )
}
