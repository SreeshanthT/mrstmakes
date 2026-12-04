import { vi } from 'vitest'

export interface Call {
  method: string
  path: string
  body: unknown
}

type Reply = { status?: number; body?: unknown }
type Route = Reply | ((call: Call) => Reply)

/** Stub fetch with "METHOD /path/" -> reply; unknown routes answer 404 in the shared error shape. */
export function mockApi(routes: Record<string, Route>) {
  const calls: Call[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const method = (init.method ?? 'GET').toUpperCase()
      const path = String(url).replace(/^\/api\/v1/, '').split('?')[0]
      let sent: unknown = init.body ?? undefined
      if (typeof init.body === 'string') {
        try {
          sent = JSON.parse(init.body)
        } catch {
          sent = init.body
        }
      }
      const call: Call = { method, path, body: sent } // uploads keep their Blob
      calls.push(call)
      const route = routes[`${method} ${path}`]
      const reply = typeof route === 'function' ? route(call) : route
      const status = reply?.status ?? (route ? 200 : 404)
      const body = reply?.body ?? (route ? {} : { error: { code: 'not_found', message: 'Not found.', fields: {} } })
      return new Response(status === 204 ? null : JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
      })
    }),
  )
  return { calls }
}

export function apiError(status: number, code: string, message: string, fields: Record<string, unknown> = {}) {
  return { status, body: { error: { code, message, fields } } }
}
