import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../App'
import type { Frame, HcQuote, HoneycombOptions } from '../../api/honeycomb'
import type { EngineNumbers, Prepared, Spec } from '../../honeycomb/cells'
import { savedHoneycombQuote } from '../../honeycomb/session'
import { apiError, mockApi, type Call } from '../../test/api'
import { POLL_MS } from './PhotoUpload'
import { ESTIMATE_DEBOUNCE_MS } from './HoneycombPage'

// a small prepared photo: a round subject in the middle, mid-grey
function prepared(): Prepared {
  const w = 60
  const h = 75
  const L = new Float32Array(w * h).fill(0.4)
  const A = new Uint8Array(w * h)
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) A[y * w + x] = (x - 30) ** 2 + (y - 35) ** 2 < 500 ? 1 : 0
  return { w, h, L, A }
}

vi.mock('../../honeycomb/loadPrepared', () => ({
  loadPrepared: vi.fn(async () => prepared()),
  canvasPng: vi.fn(async () => null),
}))

const fixture = JSON.parse(readFileSync(resolve(__dirname, '../../../../backend/apps/honeycomb/tests/fixtures/cells.json'),
  'utf-8')) as { engine: EngineNumbers; cases: { name: string; spec: Spec }[] }
const specOf = (name: string) => fixture.cases.find((c) => c.name === name)!.spec
const ENGINE: EngineNumbers = {
  ...fixture.engine,
  defaults: { orient: 'portrait', detail: 4, brightness: 0.12, contrast: 1.5, zoom: 1, panx: 0, pany: -0.2 },
  limits: { detail: [1, 5], brightness: [-0.4, 0.4], contrast: [0.8, 2.2], zoom: [1, 2.5], panx: [-1, 1], pany: [-1, 1] },
  lattice_t: 2.5,
  frame_t: 6,
}
const orient = (spec: Spec, o: 'portrait' | 'landscape') => ({ ...spec, orient: o, outer_mm: spec.outer })
const SMALL: Frame = {
  id: 1, name: 'Small', shape: 'rect', addon_name: '', addon_price: '0.00', from_price: '1499.00',
  orientations: [orient(specOf('rect portrait detail 1'), 'portrait'), orient(specOf('rect landscape zoom and pan'), 'landscape')],
}
const CIRCLE: Frame = {
  id: 5, name: 'Medium', shape: 'circle', addon_name: '', addon_price: '0.00', from_price: '2199.00',
  orientations: [orient(specOf('circle'), 'portrait')],
}
const OPTIONS: HoneycombOptions = { frames: [SMALL, CIRCLE], engine: ENGINE, eta_days: 7, currency: 'INR' }
const TOKEN = '7a1d3e2a-1f4b-4e0a-9d6f-8a1b2c3d4e5f'
const Q = `/store/honeycomb/quotes/${TOKEN}`
const quote = (over: Partial<HcQuote> = {}): HcQuote => ({
  token: TOKEN, status: 'preparing', expires_at: '2026-12-06T10:00:00Z', prepared_url: null, frame: null, settings: null,
  est_price: null, final_price: null, needs_acceptance: false, message: '', ...over,
})

function routes(polls: HcQuote[], extra: Record<string, unknown> = {}) {
  let n = 0
  return {
    'GET /store/honeycomb/options/': { body: OPTIONS },
    'POST /store/honeycomb/quotes/': {
      status: 201, body: { token: TOKEN, photo_upload_url: '/upload/photo', expires_at: '2026-12-06T10:00:00Z' },
    },
    'PUT /upload/photo': { body: {} },
    'PUT /upload/preview': { body: {} },
    [`POST ${Q}/submit/`]: { status: 202, body: { token: TOKEN, status: 'preparing' } },
    [`GET ${Q}/`]: () => ({ body: polls[Math.min(n++, polls.length - 1)] }),
    'POST /store/honeycomb/estimate/': { body: { price: '1899.00', eta_days: 7, currency: 'INR' } },
    ...extra,
  } as Parameters<typeof mockApi>[0]
}

beforeEach(() => {
  window.sessionStorage.clear()
  window.history.pushState({}, '', '/honeycomb')
  vi.useFakeTimers({ shouldAdvanceTime: true })
})
afterEach(() => vi.useRealTimers())

async function uploadPhoto() {
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  render(<App />)
  await screen.findByText('Choose a portrait')
  await user.click(screen.getByRole('checkbox'))
  const file = new File(['jpeg'], 'me.jpg', { type: 'image/jpeg' })
  await user.upload(screen.getByLabelText(/Choose a portrait/), file)
  return user
}

describe('honeycomb page', () => {
  it('is in the shop menu', async () => {
    mockApi(routes([quote()]))
    render(<App />)
    expect(screen.getByRole('link', { name: 'Honeycomb wall art' })).toHaveAttribute('href', '/honeycomb')
    expect(await screen.findByText('Choose a portrait')).toBeInTheDocument()
  })

  it('needs consent before a photo is sent', async () => {
    const { calls } = mockApi(routes([quote()]))
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
    render(<App />)
    await screen.findByText('Choose a portrait')
    await user.upload(screen.getByLabelText(/Choose a portrait/), new File(['jpeg'], 'me.jpg', { type: 'image/jpeg' }))
    expect(screen.getByRole('alert')).toHaveTextContent('tick the box')
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('uploads, waits for the cut-out, then designs with a live estimate and gets the final price', async () => {
    const { calls } = mockApi(routes(
      [quote(), quote({ status: 'ready', prepared_url: '/media/prepared.png' })],
      {
        [`POST ${Q}/price/`]: {
          status: 202, body: { ...quote({ status: 'pricing', est_price: '1899.00' }), preview_upload_url: '/upload/preview' },
        },
        [`POST ${Q}/accept/`]: { body: quote({ status: 'priced', final_price: '2499.00', needs_acceptance: false }) },
      },
    ))
    const user = await uploadPhoto()
    expect(await screen.findByRole('status')).toHaveTextContent('Cutting you out of the background')
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 2 + 50))
    expect(await screen.findByLabelText('Preview of your honeycomb wall art')).toBeInTheDocument()
    expect(savedHoneycombQuote()).toBe(TOKEN)
    expect(calls.find((c) => c.path === '/store/honeycomb/quotes/')!.body).toMatchObject({
      photo_content_type: 'image/jpeg', consent: true, turnstile_token: 'test-pass',
    })
    // the instant price, once the picture settles
    await act(() => vi.advanceTimersByTimeAsync(ESTIMATE_DEBOUNCE_MS + 50))
    expect(await screen.findByText('₹1,899')).toBeInTheDocument()
    const estimate = calls.filter((c) => c.path === '/store/honeycomb/estimate/').at(-1)!
    expect(estimate.body).toMatchObject({ frame: 1, orient: 'portrait' })
    expect((estimate.body as { lattice_mm2: number }).lattice_mm2).toBeGreaterThan(0)
    // the final price: poll until priced, then accept a price above the estimate
    mockApiPolls(calls, [quote({ status: 'pricing' }), quote({ status: 'priced', final_price: '2499.00', needs_acceptance: true })])
    await user.click(screen.getByRole('button', { name: 'Get the final price' }))
    expect(await screen.findByText(/Working out the exact print time/)).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 2 + 50))
    const accept = await screen.findByRole('button', { name: 'Accept ₹2,499' })
    expect(calls.find((c) => c.path === `${Q}/price/`)!.body).toMatchObject({
      frame: 1, settings: { orient: 'portrait', detail: 4 },
    })
    expect(calls.some((c) => c.method === 'PUT' && c.path === '/upload/preview')).toBe(false) // no canvas in jsdom
    await user.click(accept)
    expect(await screen.findByText(/Ordering opens soon/)).toBeInTheDocument()
    // a change after pricing needs a new final price
    fireEvent.change(screen.getByRole('slider', { name: 'Detail' }), { target: { value: '3' } })
    expect(await screen.findByRole('button', { name: 'Get the final price' })).toBeInTheDocument()
  })

  it('an equal-sided frame offers no orientation', async () => {
    mockApi(routes([quote({ status: 'ready', prepared_url: '/media/prepared.png' })]))
    const user = await uploadPhoto()
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS + 50))
    await screen.findByLabelText('Preview of your honeycomb wall art')
    expect(screen.getByRole('group', { name: 'Orientation' })).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: 'Circle / oval' }))
    expect(screen.queryByRole('group', { name: 'Orientation' })).not.toBeInTheDocument()
    expect(within(screen.getByRole('group', { name: 'Size' })).getByRole('radio', { checked: true }))
      .toHaveAccessibleName(/Medium · 224 × 224 mm · from ₹2,199/)
  })

  it('a photo that cannot be prepared says so in plain words', async () => {
    mockApi(routes([quote({ status: 'failed', message: 'We could not prepare this photo. Try another one.' })]))
    await uploadPhoto()
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS + 50))
    expect(await screen.findByRole('alert')).toHaveTextContent('We could not prepare this photo')
  })

  it('a price that could not be worked out can be tried again', async () => {
    const { calls } = mockApi(routes(
      [quote({ status: 'ready', prepared_url: '/media/prepared.png' })],
      { [`POST ${Q}/price/`]: apiError(409, 'wrong_status', 'This quote is pricing; there is nothing to price now') },
    ))
    const user = await uploadPhoto()
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS + 50))
    await user.click(await screen.findByRole('button', { name: 'Get the final price' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('nothing to price now')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    expect(calls.filter((c) => c.path === `${Q}/price/`)).toHaveLength(1)
  })

  it('a picture the estimate cannot price shows a short note and the page keeps working', async () => {
    mockApi(routes(
      [quote({ status: 'ready', prepared_url: '/media/prepared.png' })],
      { 'POST /store/honeycomb/estimate/': apiError(400, 'bad_estimate', 'These figures do not fit this frame') },
    ))
    await uploadPhoto()
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS + ESTIMATE_DEBOUNCE_MS + 100))
    expect(await screen.findByText(/could not be worked out for this picture/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Get the final price' })).toBeEnabled()
  })
})

/** Swap the quote poll's answers mid-test (the price step polls the same URL). */
function mockApiPolls(_calls: Call[], polls: HcQuote[]) {
  let n = 0
  const original = globalThis.fetch as unknown as (url: string, init?: RequestInit) => Promise<Response>
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit = {}) => {
    const path = String(url).replace(/^\/api\/v1/, '').split('?')[0]
    if ((init.method ?? 'GET').toUpperCase() === 'GET' && path === `${Q}/`) {
      _calls.push({ method: 'GET', path, body: undefined })
      return new Response(JSON.stringify(polls[Math.min(n++, polls.length - 1)]), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      })
    }
    return original(url, init)
  }))
  return waitFor(() => true)
}
