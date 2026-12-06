import type { StandOffer } from '../pages/Cart/AddToCart'
/** Honeycomb wall art (docs/06 "/store/honeycomb/"): options, quotes, estimate, final price. */
import type { CellStats, EngineNumbers, Settings, Spec, Style } from '../honeycomb/cells'
import { api } from './client'

export interface FrameOrientation extends Spec {
  orient: 'portrait' | 'landscape'
  outer_mm: [number, number]
}

export interface Frame {
  id: number
  name: string
  /** the honeycomb product it belongs to (#327) */
  style?: Style
  shape: 'rect' | 'hexagon' | 'circle'
  addon_name: string
  /** the price of a reference portrait at the default settings, or null while the shop cannot price */
  from_price: string | null
  orientations: FrameOrientation[]
  /** the desk stand that fits each orientation while it is listed and in stock (#340) */
  stands?: { portrait: StandOffer | null; landscape: StandOffer | null }
}

export interface HoneycombOptions {
  /** the product these frames are for (#327) */
  style?: Style
  frames: Frame[]
  engine: EngineNumbers
  eta_days: number
  currency: string
}

export type HcStatus = 'awaiting_upload' | 'preparing' | 'ready' | 'pricing' | 'priced' | 'ordered' | 'failed' | 'expired'

export interface HcQuote {
  token: string
  status: HcStatus
  expires_at: string
  prepared_url: string | null
  frame: { id: number; name: string; shape: string } | null
  settings: Settings | null
  est_price: string | null
  final_price: string | null
  needs_acceptance: boolean
  /** a plain sentence for the customer when something went wrong */
  message: string
}

const base = '/store/honeycomb'

export const honeycomb = {
  /** one product's frames (#327) */
  options: (style: Style, signal?: AbortSignal) =>
    api.get<HoneycombOptions>(`${base}/options/?style=${style}`, { signal }),
  create: (body: { photo_content_type: string; consent: true; turnstile_token: string }) =>
    api.post<{ token: string; photo_upload_url: string; expires_at: string }>(`${base}/quotes/`, body),
  submit: (token: string) => api.post<{ token: string; status: HcStatus }>(`${base}/quotes/${token}/submit/`),
  get: (token: string, signal?: AbortSignal) => api.get<HcQuote>(`${base}/quotes/${token}/`, { signal }),
  /** honeycomb and black & white: the cell stats; line art (#309): the strokes' area and the mesh size */
  estimate: (body: { frame: number; orient: string; lattice_mm2?: number; wall_mm?: number; style?: Style;
    mesh?: number; black_mm2?: number }, signal?: AbortSignal) =>
    api.post<{ price: string; eta_days: number; currency: string }>(`${base}/estimate/`, body, { signal }),
  price: (token: string, body: { frame: number; settings: Settings; lattice_mm2?: number; wall_mm?: number;
    black_mm2?: number }) =>
    api.post<HcQuote & { preview_upload_url: string }>(`${base}/quotes/${token}/price/`, body),
  accept: (token: string) => api.post<HcQuote>(`${base}/quotes/${token}/accept/`),
}

export type { CellStats }
