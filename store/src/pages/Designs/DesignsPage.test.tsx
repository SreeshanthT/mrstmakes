import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from '../../App'
import type { Design } from '../../api/designs'
import type { Quote } from '../../api/quotes'
import { apiError, mockApi } from '../../test/api'
import { readSavedQuote, saveQuote } from '../Create/quoteSession'
import DesignsPage from './DesignsPage'

// the live preview needs a worker and WebGL: covered by its own pieces; here it is a stand-in
vi.mock('./DesignPreview', () => ({
  default: ({ size }: { size: { name: string } }) => <p>Preview at {size.name}</p>,
}))

const SIZE_A = { id: 2, name: '10 x 15 cm', width_mm: '100.0', height_mm: '150.0', orientation: 'portrait' as const,
  addon_name: '' }
const SIZE_B = { id: 3, name: '15 x 20 cm', width_mm: '150.0', height_mm: '200.0', orientation: 'portrait' as const,
  addon_name: 'Wooden stand' }
const STAR: Design = {
  id: 9, name: 'Starry night', description: 'A night sky, softly lit.', image_url: '/media/catalog/designs/9/art.png?token=g',
  sizes: [{ size: SIZE_A, price: '499.00' }, { size: SIZE_B, price: '799.00' }],
}
const OPTION = (s: typeof SIZE_A) => ({ ...s, min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0',
  from_price: '219.00' })
const TOKEN = '6c7d3e2a-1f4b-4e0a-9d6f-8a1b2c3d4e5f'
const READY: Quote = { token: TOKEN, status: 'ready', size: { id: 3, name: '15 x 20 cm' }, est_price: '799.00',
  final_price: '799.00', needs_acceptance: false, expires_at: '2026-12-09T10:00:00Z', preview_url: null, message: '' }

function routes(extra = {}) {
  return {
    'GET /store/designs/': { body: [STAR] },
    'GET /store/lithophane/options/': { body: { sizes: [OPTION(SIZE_A), OPTION(SIZE_B)], turnaround_days: 5,
      currency: 'INR' } },
    ...extra,
  }
}

beforeEach(() => window.sessionStorage.clear())
afterEach(() => window.history.pushState(null, '', '/'))

describe('shop designs', () => {
  it('shows the designs on sale with their lowest price', async () => {
    mockApi(routes())
    render(<DesignsPage />)
    const grid = await screen.findByRole('list', { name: 'Designs' })
    expect(within(grid).getByText('Starry night')).toBeInTheDocument()
    expect(within(grid).getByText('from ₹499')).toBeInTheDocument()
  })

  it('a size changes the price and the preview', async () => {
    mockApi(routes())
    const user = userEvent.setup()
    render(<DesignsPage />)
    await user.click(await screen.findByRole('button', { name: /Starry night/ }))
    expect(screen.getByText('₹499', { selector: '.estimate-price' })).toBeInTheDocument()
    expect(await screen.findByText('Preview at 10 x 15 cm')).toBeInTheDocument()
    await user.click(screen.getByRole('radio', { name: /15 x 20 cm/ }))
    expect(screen.getByText('₹799', { selector: '.estimate-price' })).toBeInTheDocument()
    expect(await screen.findByText('Preview at 15 x 20 cm')).toBeInTheDocument()
  })

  it('Order makes the design quote and goes on to checkout, without an upload', async () => {
    const { calls } = mockApi(routes({
      'POST /store/lithophane/quotes/': { status: 201, body: READY },
      [`GET /store/lithophane/quotes/${TOKEN}/`]: { body: READY },
    }))
    const user = userEvent.setup()
    render(<DesignsPage />)
    await user.click(await screen.findByRole('button', { name: /Starry night/ }))
    await user.click(screen.getByRole('radio', { name: /15 x 20 cm/ }))
    await user.click(screen.getByRole('button', { name: 'Order this design' }))
    expect(await screen.findByRole('form', { name: 'Checkout' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ design: 9, size: 3, turnstile_token: 'test-pass' })
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
    expect(readSavedQuote()).toEqual({ token: TOKEN, sizeId: 3 })
  })

  it('in stock, a size goes to the cart with no wait said; another says the wait (#362)', async () => {
    const stocked: Design = { ...STAR, print_days: 6,
      sizes: [{ size: SIZE_A, price: '499.00', stock: { sku: 'LITHO-STAR-2', available: 1 } }, { size: SIZE_B, price: '799.00' }] }
    const { calls } = mockApi(routes({ 'GET /store/designs/': { body: [stocked] },
      'POST /store/cart/': { status: 201, body: { lines: [], total: '0', can_checkout: false } } }))
    const user = userEvent.setup()
    render(<DesignsPage />)
    await user.click(await screen.findByRole('button', { name: /Starry night/ }))
    expect(screen.queryByText(/Out of stock/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Order this design' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add to cart' }))
    await screen.findByText(/Added to your cart/)
    expect(calls.filter((c) => c.path === '/store/cart/' && c.method === 'POST').map((c) => c.body))
      .toEqual([{ product: 'LITHO-STAR-2', qty: 1 }])
    await user.click(screen.getByRole('radio', { name: /15 x 20 cm/ }))
    expect(screen.getByText(/Out of stock: printed to order, ships within 6 days/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Order this design' })).toBeInTheDocument()
  })

  it('says when the design is no longer on sale at that size', async () => {
    mockApi(routes({ 'POST /store/lithophane/quotes/': apiError(404, 'not_found', 'Not found.') }))
    const user = userEvent.setup()
    render(<DesignsPage />)
    await user.click(await screen.findByRole('button', { name: /Starry night/ }))
    await user.click(screen.getByRole('button', { name: 'Order this design' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('no longer on sale at this size')
  })

  it('says so when there is nothing on sale', async () => {
    mockApi(routes({ 'GET /store/designs/': { body: [] } }))
    render(<DesignsPage />)
    expect(await screen.findByText(/No designs are on sale right now/)).toBeInTheDocument()
  })

  it('is a page of its own, linked from the header', async () => {
    mockApi(routes())
    window.history.pushState(null, '', '/designs')
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Ready-made designs' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Shop designs' })).toHaveAttribute('href', '/designs')
  })

  it('a reload with a quote under way shows it, not a second one', async () => {
    saveQuote({ token: TOKEN, sizeId: 3 })
    mockApi(routes({ [`GET /store/lithophane/quotes/${TOKEN}/`]: { body: { ...READY, design: { id: 9, name: 'Starry night' } } } }))
    render(<DesignsPage />)
    expect(await screen.findByRole('heading', { name: 'Your lithophane quote' })).toBeInTheDocument()
    expect(await screen.findByRole('form', { name: 'Checkout' })).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Designs' })).not.toBeInTheDocument()
  })

  it('checkout for a design asks to agree to the terms, not to use a photo', async () => {
    mockApi(routes({
      'POST /store/lithophane/quotes/': { status: 201, body: { ...READY, design: { id: 9, name: 'Starry night' } } },
      [`GET /store/lithophane/quotes/${TOKEN}/`]: { body: { ...READY, design: { id: 9, name: 'Starry night' } } },
    }))
    const user = userEvent.setup()
    render(<DesignsPage />)
    await user.click(await screen.findByRole('button', { name: /Starry night/ }))
    expect(screen.getByRole('heading', { level: 1, name: 'Starry night' })).toHaveFocus()
    await user.click(screen.getByRole('button', { name: 'Order this design' }))
    const form = await screen.findByRole('form', { name: 'Checkout' })
    expect(within(form).getByText(/I agree to the/)).toBeInTheDocument()
    expect(within(form).queryByText(/use my photo/)).not.toBeInTheDocument()
  })
})
