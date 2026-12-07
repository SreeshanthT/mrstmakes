/** Page changes without a router library: the shell listens for `popstate` and renders by path. */
import { useEffect, useState } from 'react'

export function goTo(path: string): void {
  const here = window.location.pathname + window.location.search + window.location.hash
  // the page already open: start it afresh, without a second history entry to step back through
  if (path === here) window.history.replaceState(null, '', path)
  else window.history.pushState(null, '', path)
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

/** The path and a count of page changes: every change (a link, Back, the same page again) bumps `visit`, so the
 * shell can start the page afresh and move focus to it. */
export function useLocation(): { path: string; visit: number } {
  const [state, setState] = useState(() => ({ path: window.location.pathname, visit: 0 }))
  useEffect(() => {
    const update = () => setState((s) => ({ path: window.location.pathname, visit: s.visit + 1 }))
    window.addEventListener('popstate', update)
    return () => window.removeEventListener('popstate', update)
  }, [])
  return state
}

/** The order token in /orders/<uuid>, or null. */
export function orderToken(path: string): string | null {
  const match = /^\/orders\/([0-9a-f-]{36})\/?$/i.exec(path)
  return match ? match[1] : null
}

/** Swap the current entry for another path (an old link that moved), without adding to the history. */
export function replacePath(path: string): void {
  window.history.replaceState(null, '', path)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

export type PhotoKind = 'lithophane' | 'honeycomb'

/** The honeycomb products (#327, #328), each with its own studio page under /photo/honeycomb/. */
export type HoneycombStyle = 'honeycomb' | 'duo' | 'line'
export const HONEYCOMB_STYLES: HoneycombStyle[] = ['duo', 'honeycomb', 'line']

/** What a path shows (docs/04 "Store pages"). Unknown paths show the home page. */
export type Place =
  | { page: 'home' }
  | { page: 'photo'; kind: PhotoKind; style?: HoneycombStyle }
  | { page: 'designs'; kind: PhotoKind; id: number | null }
  | { page: 'order'; token: string }
  | { page: 'privacy' }
  | { page: 'account' }
  | { page: 'cart' }
  | { page: 'shop'; sku: string | null }
  | { page: 'moved'; to: string }

export function placeOf(path: string): Place {
  const token = orderToken(path)
  if (token) return { page: 'order', token }
  const p = path.replace(/\/+$/, '') || '/'
  if (p === '/privacy') return { page: 'privacy' }
  if (p === '/shop') return { page: 'shop', sku: null } // our stocked products (#338)
  const item = /^\/shop\/([^/]{1,120})$/.exec(p) // any SKU, encoded
  if (item) return { page: 'shop', sku: decodeURIComponent(item[1]) }
  if (p === '/cart') return { page: 'cart' } // (#339)
  if (p === '/account') return { page: 'account' } // sign in, details, addresses, orders (#337)
  if (p === '/honeycomb') return { page: 'moved', to: '/photo/honeycomb' } // the page before #301
  if (p === '/photo' || p === '/photo/lithophane') return { page: 'photo', kind: 'lithophane' }
  if (p === '/photo/honeycomb') return { page: 'photo', kind: 'honeycomb' } // the three products (#328)
  const product = /^\/photo\/honeycomb\/(honeycomb|duo|line)$/.exec(p)
  if (product) return { page: 'photo', kind: 'honeycomb', style: product[1] as HoneycombStyle }
  if (p === '/designs' || p === '/designs/lithophane') return { page: 'designs', kind: 'lithophane', id: null }
  if (p === '/designs/honeycomb') return { page: 'designs', kind: 'honeycomb', id: null }
  const design = /^\/designs\/honeycomb\/(\d{1,9})$/.exec(p)
  if (design) return { page: 'designs', kind: 'honeycomb', id: Number(design[1]) }
  return { page: 'home' }
}
