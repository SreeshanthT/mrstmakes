/**
 * A fake API for tests: routes are "METHOD /path" (path after /api/v1, query string ignored unless the
 * key includes one). Each route answers with a status and a JSON body, or a function of the request.
 */
import { vi } from 'vitest'

export interface FakeResponse {
  status?: number
  body?: unknown
}

export interface Call {
  method: string
  path: string
  query: URLSearchParams
  body: unknown
  headers: Record<string, string>
}

type Handler = FakeResponse | ((call: Call) => FakeResponse)

export function mockApi(routes: Record<string, Handler>) {
  const calls: Call[] = []
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input), 'http://localhost')
    const path = url.pathname.replace(/^\/api\/v1/, '')
    const method = (init.method ?? 'GET').toUpperCase()
    const call: Call = {
      method,
      path,
      query: url.searchParams,
      body: typeof init.body === 'string' ? JSON.parse(init.body) : undefined,
      headers: (init.headers ?? {}) as Record<string, string>,
    }
    calls.push(call)
    const withQuery = `${method} ${path}${url.search}`
    const handler = routes[withQuery] ?? routes[`${method} ${path}`]
    if (!handler) {
      return jsonResponse(404, { error: { code: 'not_found', message: `No fake for ${withQuery}`, fields: {} } })
    }
    const res = typeof handler === 'function' ? handler(call) : handler
    return jsonResponse(res.status ?? 200, res.body)
  })
  vi.stubGlobal('fetch', fetchMock)
  return { calls, fetchMock }
}

function jsonResponse(status: number, body: unknown): Response {
  if (status === 204 || body === undefined) return new Response(null, { status })
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

export function apiError(status: number, code: string, message: string, fields: Record<string, unknown> = {}) {
  return { status, body: { error: { code, message, fields } } }
}

export function page<T>(results: T[]) {
  return { count: results.length, next: null, previous: null, results }
}
