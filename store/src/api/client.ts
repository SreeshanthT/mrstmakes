/**
 * Client for the public store API (/api/v1/store, docs/06 "Public store API"). A signed-in customer's account
 * cookie (HttpOnly, #337) goes with every request; the store never reads it. Every
 * failure becomes an ApiError carrying the shared error shape {"error": {"code", "message", "fields"}}.
 */

/** In production the store may live on another origin than the API; VITE_API_BASE points at it. */
export const API_BASE: string = ((import.meta.env.VITE_API_BASE as string | undefined) ?? '/api/v1').replace(/\/+$/, '')

export type FieldErrors = Record<string, unknown>

export class ApiError extends Error {
  readonly status: number
  readonly code: string
  readonly fields: FieldErrors

  constructor(status: number, code: string, message: string, fields: FieldErrors = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.fields = fields
  }
}

interface RequestOptions {
  body?: unknown
  signal?: AbortSignal
}

async function readError(res: Response): Promise<ApiError> {
  let data: unknown = null
  try {
    data = await res.json()
  } catch {
    // not JSON (e.g. a proxy error page)
  }
  const error = (data as { error?: { code?: unknown; message?: unknown; fields?: unknown } } | null)?.error
  if (error && typeof error === 'object') {
    const fields = error.fields && typeof error.fields === 'object' ? (error.fields as FieldErrors) : {}
    return new ApiError(
      res.status,
      typeof error.code === 'string' ? error.code : 'error',
      typeof error.message === 'string' && error.message ? error.message : `Request failed (${res.status})`,
      fields,
    )
  }
  return new ApiError(res.status, 'error', `Request failed (${res.status})`)
}

async function request<T>(method: string, path: string, options: RequestOptions = {}): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(`${API_BASE}${path.startsWith('/') ? path : `/${path}`}`, {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
      credentials: 'include',
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(0, 'network_error', 'We could not reach the shop. Check your connection and try again.')
  }
  if (!res.ok) throw await readError(res)
  if (res.status === 204) return undefined as T
  return (await res.json()) as T
}

export const api = {
  get: <T>(path: string, options?: Omit<RequestOptions, 'body'>) => request<T>('GET', path, options),
  post: <T>(path: string, body?: unknown, options?: Omit<RequestOptions, 'body'>) =>
    request<T>('POST', path, { ...options, body: body ?? {} }),
  patch: <T>(path: string, body: unknown) => request<T>('PATCH', path, { body }),
  delete: <T>(path: string) => request<T>('DELETE', path),
}

/** The messages for one field, flattened to strings. */
export function fieldErrors(error: unknown, field: string): string[] {
  if (!(error instanceof ApiError)) return []
  const value = error.fields[field]
  if (Array.isArray(value)) return value.map(String)
  if (typeof value === 'string') return [value]
  return []
}

/** A sentence for a banner: the API's message, or a plain one for anything unexpected. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return 'Too many tries in a short time. Please wait a minute and try again.'
    return error.message
  }
  // the store's own plain errors carry a sentence for the customer; browser errors (TypeError...) do not
  if (error instanceof Error && error.constructor === Error && error.message) return error.message
  return 'Something went wrong. Please try again.'
}
