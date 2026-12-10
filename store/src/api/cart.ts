/** The cart (docs/06 "/store/cart/"; #339). Signed in, it is the account's, on the server. Signed out, it lives in this
 * browser and moves into the account at sign-in. Also the wishlist. */
import { useEffect, useState } from 'react'
import { onSignIn, useAccount } from './account'
import { api } from './client'
import type { Checkout, NewOrder } from './orders'

export interface CartLine {
  id: number
  kind: 'product' | 'quote'
  sku?: string
  quote?: string
  name: string
  detail: string
  image_url: string | null
  qty: number
  available?: number
  /** a product line's page: the shop's, or the design's for a design printed ahead (#361) */
  link?: string
  unit_price: string | null
  line_total: string | null
  problem: string | null
  /** the price it was when added, when it changed since */
  price_changed: string | null
}

export interface Cart {
  lines: CartLine[]
  total: string
  can_checkout: boolean
  /** a line is made from the customer's own photo: the checkout asks to use it */
  photo?: boolean
}

/** A frame's desk stand on offer (#340): listed and in stock. */
export interface StandOffer {
  sku: string
  name: string
  price: string
  image_url: string | null
}

export type LocalLine = { product: string; qty: number } | { quote: string }

export interface WishlistRow {
  id: number
  kind: 'product' | 'design' | 'honeycomb_design'
  name: string
  price: string | null
  link: string
  image_url: string | null
  on_sale: boolean
}

export const cartApi = {
  get: (signal?: AbortSignal) => api.get<Cart>('/store/cart/', { signal }),
  add: (line: LocalLine) => api.post<Cart>('/store/cart/', line),
  setQty: (id: number, qty: number) => api.patch<Cart>(`/store/cart/${id}/`, { qty }),
  remove: (id: number) => api.delete<Cart>(`/store/cart/${id}/`),
  merge: (lines: LocalLine[]) => api.post<Cart>('/store/cart/merge/', { lines }),
  /** `total`: the cart total the customer saw; another one is refused (409 price_changed) */
  checkout: (body: Omit<NewOrder, 'quote'> & { total: string }) => api.post<Checkout>('/store/cart/checkout/', body),
  wishlist: (signal?: AbortSignal) => api.get<WishlistRow[]>('/store/account/wishlist/', { signal }),
  wish: (body: { product: string } | { honeycomb_design: number }) =>
    api.post<WishlistRow[]>('/store/account/wishlist/', body),
  unwish: (id: number) => api.delete<WishlistRow[]>(`/store/account/wishlist/${id}/`),
}

// ---- the browser's cart (signed out) ----

const KEY = 'msm.store.cart'

export function readLocal(): LocalLine[] {
  try {
    const value = JSON.parse(window.localStorage.getItem(KEY) ?? '[]') as unknown
    return Array.isArray(value) ? (value as LocalLine[]).slice(0, 30) : []
  } catch {
    return []
  }
}

function writeLocal(lines: LocalLine[]): void {
  try {
    if (lines.length) window.localStorage.setItem(KEY, JSON.stringify(lines))
    else window.localStorage.removeItem(KEY)
  } catch {
    // storage blocked: the line is kept only until the page closes
  }
  notify()
}

// ---- how many things are in the cart, for the header ----

let count = 0
const listeners = new Set<(n: number) => void>()

function setCount(n: number): void {
  count = n
  for (const l of listeners) l(n)
}

function notify(): void {
  setCount(readLocal().reduce((n, l) => n + ('qty' in l ? l.qty : 1), 0))
}

export function countOf(cart: Cart): number {
  return cart.lines.reduce((n, l) => n + l.qty, 0)
}

/** Tell the header about a cart just read from the server. */
export function cartChanged(cart: Cart): void {
  setCount(countOf(cart))
}

/** Add to the cart: the account's when signed in, else this browser's. */
export async function addToCart(line: LocalLine, signedIn: boolean): Promise<void> {
  if (signedIn) {
    cartChanged(await cartApi.add(line))
    return
  }
  const lines = readLocal()
  if ('product' in line) {
    const same = lines.find((l) => 'product' in l && l.product === line.product) as { product: string; qty: number } | undefined
    if (same) same.qty = Math.min(20, same.qty + line.qty)
    else lines.push(line)
  } else if (!lines.some((l) => 'quote' in l && l.quote === line.quote)) {
    lines.push(line)
  }
  writeLocal(lines)
}

export function removeLocal(index: number): void {
  const lines = readLocal()
  lines.splice(index, 1)
  writeLocal(lines)
}

// at sign-in the browser's cart moves into the account; readers wait for it (whenMerged), so none shows the
// cart from before the merge
let merging: Promise<void> = Promise.resolve()

export function whenMerged(): Promise<void> {
  return merging
}

onSignIn(() => {
  const lines = readLocal()
  if (!lines.length) return
  merging = cartApi.merge(lines).then((cart) => {
    writeLocal([])
    cartChanged(cart)
  }).catch(() => {
    // kept in the browser; merged at the next sign-in
  })
})

/** The number of things in the cart, for the header. */
export function useCartCount(): number {
  const me = useAccount()
  const [value, setValue] = useState(count)
  useEffect(() => {
    listeners.add(setValue)
    return () => {
      listeners.delete(setValue)
    }
  }, [])
  useEffect(() => {
    if (me === null) notify()
    else if (me) whenMerged().then(() => cartApi.get()).then(cartChanged).catch(() => undefined)
  }, [me])
  return value
}
