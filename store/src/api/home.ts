/** The store home page (docs/06 "GET /store/home/"): the Trending designs and the workshop cards. */
import { api } from './client'

export interface FeaturedDesign {
  kind: 'lithophane' | 'honeycomb'
  id: number
  name: string
  description: string
  /** a short-lived link to the artwork */
  image_url: string
  /** the lowest price it sells at */
  from_price: string
  /** honeycomb designs: the product (#311, #329) */
  style?: 'honeycomb' | 'duo' | 'line'
}

export interface ShowcaseCard {
  id: number
  title: string
  text: string
  /** a page in this store, or null */
  link: string | null
  badge: 'none' | 'new' | 'coming_soon'
  image_url: string | null
}

export interface StoreHome {
  featured: FeaturedDesign[]
  showcase: ShowcaseCard[]
}

export const home = {
  get: (signal?: AbortSignal) => api.get<StoreHome>('/store/home/', { signal }),
}

/** Where a featured design opens. */
export const designHref = (d: Pick<FeaturedDesign, 'kind' | 'id'>) =>
  d.kind === 'honeycomb' ? `/designs/honeycomb/${d.id}` : `/designs/lithophane?d=${d.id}`
