/** Ready-made designs (docs/06 "GET /store/designs/"): the list, and a quote for one design at one size. */
import { api } from './client'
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
  /** the sizes it is ready at, each with its price (add-on included) */
  sizes: { size: DesignSize; price: string }[]
}

export const designs = {
  list: (signal?: AbortSignal) => api.get<Design[]>('/store/designs/', { signal }),
  /** ready at once: no upload, no slicing */
  quote: (design: number, size: number, turnstileToken: string) =>
    api.post<Quote>('/store/lithophane/quotes/', { design, size, turnstile_token: turnstileToken }),
}
