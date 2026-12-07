/** Ready-made designs (docs/06 "GET /store/designs/"): the list, and a quote for one design at one size. */
import type { StandOffer } from './cart'
import { api } from './client'
import type { HcQuote } from './honeycomb'
import type { Quote } from './quotes'

export interface DesignSize {
  id: number
  name: string
  width_mm: string
  height_mm: string
  orientation: 'portrait' | 'landscape' | 'square'
  addon_name: string
}

export interface Design {
  id: number
  name: string
  description: string
  /** a short-lived link to the artwork */
  image_url: string
  /** the sizes it is ready at, each with its price (add-on included); `stock` while printed ahead and in stock
   * at that size (#362): ordered through the cart, shipped from stock */
  sizes: { size: DesignSize; price: string; stock?: { sku: string; available: number } | null }[]
  /** out of stock, a size is printed to order and ships within this many days (#362) */
  print_days?: number
}

export const designs = {
  list: (signal?: AbortSignal) => api.get<Design[]>('/store/designs/', { signal }),
  /** ready at once: no upload, no slicing */
  quote: (design: number, size: number, turnstileToken: string) =>
    api.post<Quote>('/store/lithophane/quotes/', { design, size, turnstile_token: turnstileToken }),
}

/** GET /store/designs/?kind=honeycomb: a ready-made honeycomb design with its price in each frame. */
export interface HoneycombDesign {
  id: number
  kind: 'honeycomb'
  name: string
  description: string
  image_url: string
  orient: 'portrait' | 'landscape'
  /** line art (#311): black lines on a white honeycomb, two colours */
  style?: 'honeycomb' | 'duo' | 'line'
  frames: { frame: { id: number; name: string; shape: 'rect' | 'hexagon' | 'circle'; addon_name: string }; price: string
    /** the desk stand for the design's orientation, while in stock (#340) */
    stand?: StandOffer | null
    /** printed ahead and in stock in this frame (#361): ordered through the cart, shipped from stock */
    stock?: { sku: string; available: number } | null }[]
  /** out of stock, a frame is printed to order and ships within this many days (#361) */
  print_days?: number
}

export const honeycombDesigns = {
  list: (signal?: AbortSignal) => api.get<HoneycombDesign[]>('/store/designs/?kind=honeycomb', { signal }),
  /** priced and accepted at once: no upload */
  quote: (design: number, frame: number, turnstileToken: string) =>
    api.post<HcQuote>('/store/honeycomb/quotes/', { design, frame, turnstile_token: turnstileToken }),
}
