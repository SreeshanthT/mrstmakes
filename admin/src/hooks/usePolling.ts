import { useEffect, useRef } from 'react'

export const LIVE_INTERVAL_MS = 10_000

/**
 * Call `reload` every `ms` while `enabled`, but only while the page is visible and the previous load
 * has finished (`busy` false). Used for the live printer status, which the bridge refreshes every 10 s.
 */
export function usePolling(reload: () => void, { ms = LIVE_INTERVAL_MS, enabled = true, busy = false } = {}) {
  const latest = useRef({ reload, busy })
  useEffect(() => {
    latest.current = { reload, busy }
  })
  useEffect(() => {
    if (!enabled) return
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'hidden' || latest.current.busy) return
      latest.current.reload()
    }, ms)
    return () => window.clearInterval(timer)
  }, [ms, enabled])
}
