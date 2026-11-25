import { useCallback, useEffect, useState } from 'react'

interface ApiData<T> {
  data: T | null
  error: unknown
  loading: boolean
  reload: () => void
}

/**
 * Load data on mount and whenever `deps` change; `reload()` fetches again. The loader receives an
 * AbortSignal so a superseded request never overwrites newer data.
 *
 * `deps` must list every value the loader reads from props or state (like useEffect deps); a loader
 * defined at module level needs none.
 */
export function useApiData<T>(loader: (signal: AbortSignal) => Promise<T>, deps: readonly unknown[] = []): ApiData<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)

  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(loader, deps)

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    load(controller.signal)
      .then((value) => {
        if (!controller.signal.aborted) setData(value)
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setError(err)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [load, tick])

  const reload = useCallback(() => setTick((n) => n + 1), [])
  return { data, error, loading, reload }
}
