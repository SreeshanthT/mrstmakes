/**
 * Typed client for the Ops core API (/api/v1). Every failure becomes an ApiError carrying the
 * shared error shape {"error": {"code", "message", "fields"}} from apps/core/exceptions.py.
 */
import { readToken } from '../auth/storage'

export const API_BASE = '/api/v1'

/** Field errors as the API sends them: a list of messages, or nested objects/lists for nested inputs. */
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

/** DRF page from PageNumberPagination. */
export interface Page<T> {
  count: number
  next: string | null
  previous: string | null
  results: T[]
}

let onUnauthorized: (() => void) | null = null

/** The auth layer registers this so any 401 ends the session and shows the login page. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler
}

type Query = Record<string, string | number | boolean | undefined | null>

interface RequestOptions {
  body?: unknown
  query?: Query
  signal?: AbortSignal
  /** Send the request without the token (login). */
  anonymous?: boolean
  /** Extra request headers, e.g. Idempotency-Key for an action that must not run twice. */
  headers?: Record<string, string>
}

function buildUrl(path: string, query?: Query): string {
  const url = `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`
  if (!query) return url
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null && value !== '') params.set(key, String(value))
  }
  const qs = params.toString()
  return qs ? `${url}?${qs}` : url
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
  const headers: Record<string, string> = { ...options.headers, Accept: 'application/json' }
  const token = options.anonymous ? null : readToken()
  if (token) headers.Authorization = `Token ${token}`
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'

  let res: Response
  try {
    res = await fetch(buildUrl(path, options.query), {
      method,
      headers,
      body: options.body === undefined ? undefined : JSON.stringify(options.body),
      signal: options.signal,
    })
  } catch (err) {
    if (err instanceof DOMException && err.name === 'AbortError') throw err
    throw new ApiError(0, 'network_error', 'Cannot reach the server. Check your connection and try again.')
  }

  if (!res.ok) {
    const error = await readError(res)
    // only the current session ends: a late 401 for a token replaced by a new login is ignored
    if (res.status === 401 && token && readToken() === token) onUnauthorized?.()
    throw error
  }
  if (res.status === 204) return undefined as T
  const text = await res.text()
  if (!text) return undefined as T
  try {
    return JSON.parse(text) as T
  } catch {
    throw new ApiError(res.status, 'bad_response', 'The server sent an unexpected answer. Try again.')
  }
}

const MAX_PAGES = 100

/** Every row of a paginated list: follows DRF `next` links until the last page. */
async function getAll<T>(path: string, options: Omit<RequestOptions, 'body'> = {}): Promise<T[]> {
  const rows: T[] = []
  let page = await request<Page<T>>('GET', path, options)
  rows.push(...page.results)
  for (let pages = 1; page.next; pages++) {
    if (pages >= MAX_PAGES) throw new ApiError(0, 'too_many_pages', `The list has more than ${MAX_PAGES} pages`)
    const next = new URL(page.next, window.location.origin)
    // keep what follows /api/v1, so a prefix in front of it (or another host in the link) does not matter
    const at = next.pathname.indexOf(API_BASE)
    const nextPath = (at >= 0 ? next.pathname.slice(at + API_BASE.length) : next.pathname) + next.search
    page = await request<Page<T>>('GET', nextPath, { signal: options.signal })
    rows.push(...page.results)
  }
  return rows
}

/**
 * PUT a file to an upload link from the API (an S3 presigned URL, or a local storage link in development).
 * The link itself is the permission, so no token is sent: S3 refuses a request with a second auth method.
 */
async function putFile(url: string, file: Blob, contentType: string): Promise<void> {
  let res: Response
  try {
    res = await fetch(url, { method: 'PUT', headers: { 'Content-Type': contentType }, body: file })
  } catch {
    throw new ApiError(0, 'network_error', 'Cannot reach the file storage. Check your connection and try again.')
  }
  if (!res.ok) {
    const error = await readError(res) // local links answer in the shared error shape; S3 answers XML
    throw error.code === 'error' ? new ApiError(res.status, 'upload_failed', `The upload failed (${res.status})`) : error
  }
}

export const api = {
  get: <T>(path: string, options?: Omit<RequestOptions, 'body'>) => request<T>('GET', path, options),
  getAll,
  post: <T>(path: string, body?: unknown, options?: RequestOptions) => request<T>('POST', path, { ...options, body }),
  patch: <T>(path: string, body: unknown, options?: RequestOptions) => request<T>('PATCH', path, { ...options, body }),
  delete: <T = void>(path: string, options?: RequestOptions) => request<T>('DELETE', path, options),
  putFile,
}

/**
 * Messages for one input from ApiError.fields. Nested errors (e.g. spools[0].grams_used) are
 * flattened, so a field shows every message that belongs to it.
 */
export function fieldErrors(error: unknown, name: string): string[] {
  if (!(error instanceof ApiError)) return []
  return flatten(error.fields[name])
}

function flatten(value: unknown): string[] {
  if (value === undefined || value === null) return []
  if (typeof value === 'string') return [value]
  if (Array.isArray(value)) return value.flatMap(flatten)
  if (typeof value === 'object') return Object.values(value as Record<string, unknown>).flatMap(flatten)
  return [String(value)]
}

/** Errors not tied to an input (for a banner): non_field_errors, detail, or the main message. */
export function formErrorMessage(error: unknown, knownFields: string[] = []): string | null {
  if (!error) return null
  if (!(error instanceof ApiError)) return error instanceof Error ? error.message : 'Something went wrong'
  const general = flatten(error.fields.non_field_errors)
  if (general.length) return general.join(' ')
  const unknown = Object.keys(error.fields).filter((k) => k !== 'non_field_errors' && !knownFields.includes(k))
  const fieldsShown = Object.keys(error.fields).length > 0 && unknown.length === 0
  return fieldsShown ? null : error.message
}
