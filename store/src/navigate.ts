/** Page changes without a router library: the shell listens for `popstate` and renders by path. */
import { useEffect, useState } from 'react'

export function goTo(path: string): void {
  window.history.pushState(null, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
  window.scrollTo?.(0, 0)
}

export function usePath(): string {
  const [path, setPath] = useState(() => window.location.pathname)
  useEffect(() => {
    const update = () => setPath(window.location.pathname)
    window.addEventListener('popstate', update)
    return () => window.removeEventListener('popstate', update)
  }, [])
  return path
}

/** The order token in /orders/<uuid>, or null. */
export function orderToken(path: string): string | null {
  const match = /^\/orders\/([0-9a-f-]{36})\/?$/i.exec(path)
  return match ? match[1] : null
}
