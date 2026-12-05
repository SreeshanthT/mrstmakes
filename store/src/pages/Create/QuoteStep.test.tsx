import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../App'
import type { Quote } from '../../api/quotes'
import type { SizeOption } from '../../api/types'
import type { Model } from '../../heightmap/useHeightmap'
import { apiError, mockApi } from '../../test/api'
import QuoteStep from './QuoteStep'
import { POLL_MS, readSavedQuote, saveQuote } from './quoteSession'

vi.mock('../../preview/backlit', () => ({
  renderPreviewPng: vi.fn(async () => new Blob(['png'], { type: 'image/png' })),
}))

const SIZE: SizeOption = {
  id: 2, name: '10 x 15 cm', width_mm: '100.0', height_mm: '150.0', orientation: 'portrait',
  min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0', addon_name: '', addon_price: '0.00',
  from_price: '219.00',
}

const MODEL: Model = {
  heightmap: new Float64Array(4), nx: 1, ny: 1,
  stats: { volume_mm3: 30000, max_thickness: 3, footprint: [100, 150], detail_mm: 7000 },
  photo: new Blob(['jpeg'], { type: 'image/jpeg' }), crop: { x: 0, y: 0, width: 800, height: 1200 },
  params: { widthMm: 100, heightMm: 150, minMm: 0.8, maxMm: 3, borderMm: 3, brightness: 0.1, contrast: 1.2 },
  sizeId: 2,
}

const TOKEN = '6c7d3e2a-1f4b-4e0a-9d6f-8a1b2c3d4e5f'
const quote = (over: Partial<Quote> = {}): Quote => ({
  token: TOKEN, status: 'slicing', size: { id: 2, name: '10 x 15 cm' }, est_price: '349.00', final_price: null,
  needs_acceptance: false, expires_at: '2026-12-09T10:00:00Z', preview_url: null, message: '', ...over,
})

function routes(polls: Quote[], extra = {}) {
  let n = 0
  return {
    'POST /store/lithophane/quotes/': {
      status: 201,
      body: { token: TOKEN, photo_upload_url: '/upload/photo', preview_upload_url: '/upload/preview', est_price: '349.00',
        expires_at: '2026-12-09T10:00:00Z' },
    },
    'PUT /upload/photo': { status: 200, body: {} },
    'PUT /upload/preview': { status: 200, body: {} },
    [`POST /store/lithophane/quotes/${TOKEN}/submit/`]: { status: 202, body: { token: TOKEN, status: 'slicing' } },
    [`GET /store/lithophane/quotes/${TOKEN}/`]: () => ({ body: polls[Math.min(n++, polls.length - 1)] }),
    ...extra,
  }
}

beforeEach(() => {
  window.history.pushState(null, '', '/photo/lithophane') // the lithophane shop (#301)
  window.sessionStorage.clear()
  vi.useFakeTimers({ shouldAdvanceTime: true })
})
afterEach(() => vi.useRealTimers())

async function continueWithConsent() {
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime })
  render(<QuoteStep size={SIZE} model={MODEL} />)
  expect(screen.getByRole('button', { name: 'Continue' })).toBeDisabled() // consent first
  await user.click(screen.getByRole('checkbox'))
  await user.click(screen.getByRole('button', { name: 'Continue' }))
  return user
}

describe('quote step', () => {
  it('creates the quote, uploads both files, submits and shows the final price', async () => {
    const { calls } = mockApi(routes([quote(), quote({ status: 'ready', final_price: '369.00' })]))
    await continueWithConsent()
    expect(await screen.findByText(/slicing your model/)).toBeInTheDocument()
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS + 10))
    expect(await screen.findByText('₹369')).toBeInTheDocument()
    expect(screen.getByText('Final price')).toBeInTheDocument()
    const create = calls.find((c) => c.path === '/store/lithophane/quotes/')!
    expect(create.body).toEqual({
      size: 2, params: { brightness: 0.1, contrast: 1.2 }, volume_mm3: 30000, detail_mm: 7000,
      photo_content_type: 'image/jpeg', preview_content_type: 'image/png', consent: true, turnstile_token: 'test-pass',
    })
    expect(calls.map((c) => `${c.method} ${c.path}`).slice(0, 4)).toEqual([
      'POST /store/lithophane/quotes/', 'PUT /upload/photo', 'PUT /upload/preview',
      `POST /store/lithophane/quotes/${TOKEN}/submit/`,
    ])
    expect(readSavedQuote()).toEqual({ token: TOKEN, sizeId: 2 })
  })

  it('asks the customer to accept a dearer final price', async () => {
    const accepted = quote({ status: 'ready', final_price: '499.00', needs_acceptance: false })
    const { calls } = mockApi(routes([quote({ status: 'ready', final_price: '499.00', needs_acceptance: true })], {
      [`POST /store/lithophane/quotes/${TOKEN}/accept/`]: { body: accepted },
    }))
    const user = await continueWithConsent()
    await user.click(await screen.findByRole('button', { name: 'Accept ₹499' }))
    expect(await screen.findByRole('form', { name: 'Checkout' })).toBeInTheDocument() // accepted: checkout opens
    expect(calls.some((c) => c.path.endsWith('/accept/'))).toBe(true)
  })

  it('a failed quote offers to try again', async () => {
    mockApi(routes([quote({ status: 'failed', message: 'We could not prepare this photo.' })]))
    const user = await continueWithConsent()
    expect(await screen.findByRole('alert')).toHaveTextContent('could not prepare this photo')
    expect(readSavedQuote()).toBeNull()
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByRole('button', { name: 'Continue' })).toBeInTheDocument()
  })

  it('an expired quote says so', async () => {
    mockApi(routes([quote({ status: 'expired' })]))
    await continueWithConsent()
    expect(await screen.findByRole('alert')).toHaveTextContent('expired')
  })

  it('an upload that fails twice stops before anything is sliced', async () => {
    const { calls } = mockApi(routes([quote()], {
      'PUT /upload/photo': { status: 403, body: {} },
      [`POST /store/lithophane/quotes/${TOKEN}/upload-links/`]: {
        body: { token: TOKEN, photo_upload_url: '/upload/photo', preview_upload_url: '/upload/preview' },
      },
    }))
    await continueWithConsent()
    expect(await screen.findByRole('alert')).toHaveTextContent('could not be sent')
    expect(calls.some((c) => c.path.endsWith('/submit/'))).toBe(false)
  })

  it('a create error (e.g. the anti-bot check) shows the reason', async () => {
    mockApi(routes([], { 'POST /store/lithophane/quotes/': apiError(400, 'captcha_failed', 'The anti-bot check failed') }))
    await continueWithConsent()
    expect(await screen.findByRole('alert')).toHaveTextContent('anti-bot check failed')
  })
})

describe('quote step, hard cases', () => {
  it('goes ahead with the photo alone when the lit picture cannot be drawn', async () => {
    const { renderPreviewPng } = await import('../../preview/backlit')
    vi.mocked(renderPreviewPng).mockRejectedValueOnce(new ReferenceError('OffscreenCanvas is not defined'))
    const { calls } = mockApi(routes([quote({ status: 'ready', final_price: '369.00' })]))
    await continueWithConsent()
    expect(await screen.findByText('₹369')).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/upload/preview')).toBe(false)
    expect(calls.filter((c) => c.path === '/store/lithophane/quotes/')).toHaveLength(1)
  })

  it('a failed submit is retried on the same quote, not a new one', async () => {
    let failSubmit = true
    const { calls } = mockApi(routes([quote({ status: 'ready', final_price: '369.00' })], {
      [`POST /store/lithophane/quotes/${TOKEN}/submit/`]: () =>
        failSubmit ? apiError(502, 'error', 'Bad gateway') : { status: 202, body: { token: TOKEN, status: 'slicing' } },
    }))
    const user = await continueWithConsent()
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    failSubmit = false
    await user.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByText('₹369')).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/store/lithophane/quotes/')).toHaveLength(1) // one quote only
  })

  it('a submit the server already took (answer lost) is followed, not repeated', async () => {
    mockApi(routes([quote({ status: 'ready', final_price: '369.00' })], {
      [`POST /store/lithophane/quotes/${TOKEN}/submit/`]: apiError(409, 'wrong_status', 'This quote is slicing', {
        status: 'slicing',
      }),
    }))
    await continueWithConsent()
    expect(await screen.findByText('₹369')).toBeInTheDocument()
  })
})

describe('resume', () => {
  it('a quote from before a reload shows where it is', async () => {
    saveQuote({ token: TOKEN, sizeId: 2 })
    mockApi({
      'GET /store/lithophane/options/': { body: { sizes: [SIZE], turnaround_days: 7, currency: 'INR' } },
      [`GET /store/lithophane/quotes/${TOKEN}/`]: { body: quote({ status: 'ready', final_price: '369.00' }) },
    })
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Your lithophane quote' })).toBeInTheDocument()
    expect(await screen.findByText('₹369')).toBeInTheDocument()
  })

  it('a quote the shop no longer has is dropped', async () => {
    saveQuote({ token: TOKEN, sizeId: 2 })
    mockApi({ 'GET /store/lithophane/options/': { body: { sizes: [SIZE], turnaround_days: 7, currency: 'INR' } } })
    render(<App />)
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('no longer available'))
    expect(readSavedQuote()).toBeNull()
  })
})
