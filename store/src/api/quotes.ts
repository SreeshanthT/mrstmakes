/** Quotes (docs/06 "Public store API"): create, upload the photo, submit, follow, accept. */
import { ApiError, api } from './client'

export type QuoteStatusName = 'awaiting_upload' | 'slicing' | 'ready' | 'failed' | 'expired' | 'ordered'

export interface Quote {
  token: string
  status: QuoteStatusName
  size: { id: number; name: string }
  /** a ready-made design (no photo), else null */
  design?: { id: number; name: string } | null
  est_price: string | null
  final_price: string | null
  needs_acceptance: boolean
  expires_at: string
  preview_url: string | null
  /** a plain sentence when the quote failed */
  message: string
}

export interface CreatedQuote {
  token: string
  photo_upload_url: string
  preview_upload_url: string
  est_price: string
  expires_at: string
}

export interface NewQuote {
  size: number
  params: { brightness: number; contrast: number }
  volume_mm3: number
  detail_mm: number
  photo_content_type: string
  preview_content_type: string
  consent: true
  turnstile_token: string
}

const base = (token: string) => `/store/lithophane/quotes/${token}`

export const quotes = {
  create: (body: NewQuote) => api.post<CreatedQuote>('/store/lithophane/quotes/', body),
  submit: (token: string) => api.post<{ token: string; status: QuoteStatusName }>(`${base(token)}/submit/`),
  get: (token: string, signal?: AbortSignal) => api.get<Quote>(`${base(token)}/`, { signal }),
  accept: (token: string) => api.post<Quote>(`${base(token)}/accept/`),
  uploadLinks: (token: string) =>
    api.post<{ token: string; photo_upload_url: string; preview_upload_url: string }>(`${base(token)}/upload-links/`),
}

/** PUT a file straight to its signed storage link (S3, or the API's own link without S3). */
export async function upload(url: string, file: Blob, contentType: string): Promise<void> {
  let res: Response
  try {
    res = await fetch(url, { method: 'PUT', body: file, headers: { 'Content-Type': contentType } })
  } catch {
    throw new ApiError(0, 'upload_failed', 'The photo could not be sent. Check your connection and try again.')
  }
  if (!res.ok) throw new ApiError(res.status, 'upload_failed', 'The photo could not be sent. Please try again.')
}
