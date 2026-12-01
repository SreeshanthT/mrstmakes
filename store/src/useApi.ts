import { useCallback, useEffect, useState } from 'react'

export interface ApiData<T> {
  data: T | null
  error: unknown
  loading: boolean
  reload: () => void
}

/** Load once (and again on reload); aborts when the component goes away. */
export function useApi<T>(loader: (signal: AbortSignal) => Promise<T>): ApiData<T> {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<unknown>(null)
  const [loading, setLoading] = useState(true)
  const [round, setRound] = useState(0)
  const reload = useCallback(() => setRound((r) => r + 1), [])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setError(null)
    loader(controller.signal)
      .then((value) => setData(value))
      .catch((err: unknown) => {
        if (!(err instanceof DOMException && err.name === 'AbortError')) setError(err)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the loader is fixed for a screen; reload() refetches
  }, [round])

  return { data, error, loading, reload }
}
