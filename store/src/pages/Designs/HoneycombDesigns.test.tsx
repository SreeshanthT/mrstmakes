import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'
import App from '../../App'
import type { HoneycombDesign } from '../../api/designs'
import type { HcQuote } from '../../api/honeycomb'
import { apiError, mockApi } from '../../test/api'

const LOTUS: HoneycombDesign = {
  id: 4, kind: 'honeycomb', name: 'Lotus', description: 'A soft lotus.', image_url: '/media/lotus.jpg',
  orient: 'portrait',
  frames: [
    { frame: { id: 1, name: 'Small', shape: 'rect', addon_name: '' }, price: '1899.00' },
    { frame: { id: 3, name: 'Large', shape: 'hexagon', addon_name: 'Hanging kit' }, price: '2999.00' },
  ],
}
const TOKEN = '7d8e3e2a-1f4b-4e0a-9d6f-8a1b2c3d4e5f'
const PRICED: HcQuote = {
  token: TOKEN, status: 'priced', expires_at: '2026-12-09T10:00:00Z', prepared_url: null,
  frame: { id: 3, name: 'Large', shape: 'hexagon' }, settings: null, est_price: '2999.00', final_price: '2999.00',
  needs_acceptance: false, message: '',
}
const LIST = 'GET /store/designs/?kind=honeycomb'

beforeEach(() => window.sessionStorage.clear())

describe('honeycomb designs', () => {
  it('has its own tab in Shop designs, with each design and its lowest price', async () => {
    window.history.pushState(null, '', '/designs/honeycomb')
    mockApi({ [LIST]: { body: [LOTUS] } })
    render(<App />)
    const list = await screen.findByRole('list', { name: 'Honeycomb designs' })
    const card = within(list).getByRole('link', { name: /Lotus/ })
    expect(card).toHaveAttribute('href', '/designs/honeycomb/4')
    expect(card).toHaveTextContent('from ₹1,899')
    expect(card).toHaveTextContent('All black · with an optional desk stand')  // its chip (#341)
    const tabs = screen.getByRole('navigation', { name: 'Product line' })
    expect(within(tabs).getByRole('link', { name: 'Honeycomb portrait' })).toHaveAttribute('aria-current', 'page')
  })

  it('says when a design is line art, on its card and its page', async () => {
    window.history.pushState(null, '', '/designs/honeycomb')
    mockApi({ [LIST]: { body: [{ ...LOTUS, style: 'line' }] } })
    const user = userEvent.setup()
    render(<App />)
    const card = await screen.findByRole('link', { name: /Lotus/ })
    expect(card).toHaveTextContent('Line art · two colours')
    await user.click(card)
    expect(await screen.findByText('Line art on honeycomb', { selector: '.eyebrow' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /More line art on honeycomb designs/ }))
      .toHaveAttribute('href', '/designs/honeycomb?style=line')
  })

  it('lists one product with ?style=, with a chip per product', async () => {
    window.history.pushState(null, '', '/designs/honeycomb?style=duo')
    mockApi({ [LIST]: { body: [{ ...LOTUS, style: 'duo' }, { ...LOTUS, id: 5, name: 'Rose', style: 'line' }] } })
    const user = userEvent.setup()
    render(<App />)
    const card = await screen.findByRole('link', { name: /Lotus/ })
    expect(card).toHaveTextContent('Black & white · two colours')
    expect(screen.queryByRole('link', { name: /Rose/ })).not.toBeInTheDocument()
    const chips = screen.getByRole('navigation', { name: 'Honeycomb product' })
    expect(within(chips).getByRole('link', { name: 'Black & white' })).toHaveAttribute('aria-current', 'page')
    await user.click(within(chips).getByRole('link', { name: 'All' }))
    expect(await screen.findByRole('link', { name: /Rose/ })).toBeInTheDocument()
  })

  it('opens a design, picks a frame and orders it straight into checkout, no upload', async () => {
    window.history.pushState(null, '', '/designs/honeycomb')
    const { calls } = mockApi({
      [LIST]: { body: [LOTUS] },
      'POST /store/honeycomb/quotes/': { status: 201, body: PRICED },
    })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('link', { name: /Lotus/ }))
    expect(window.location.pathname).toBe('/designs/honeycomb/4')
    expect(await screen.findByRole('heading', { level: 1, name: 'Lotus' })).toHaveFocus()
    await user.click(screen.getByRole('radio', { name: /Large hexagon, with hanging kit/ }))
    expect(screen.getByText('Price', { selector: '.estimate-label' }).parentElement).toHaveTextContent('₹2,999')
    await user.click(screen.getByRole('button', { name: 'Order this design' }))
    const form = await screen.findByRole('form', { name: 'Checkout' })
    expect(within(form).getByText(/I agree to the/)).toBeInTheDocument()
    expect(within(form).queryByText(/use my photo/)).not.toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ design: 4, frame: 3, turnstile_token: 'test-pass' })
    expect(calls.find((c) => c.path === '/store/designs/')!.query).toBe('kind=honeycomb')
  })

  it('adds the desk stand to the order through the cart when ticked (#340)', async () => {
    window.history.pushState(null, '', '/designs/honeycomb/4')
    const stand = { sku: 'STAND-3-P', name: 'Desk stand – Large', price: '249.00', image_url: null }
    const { calls } = mockApi({
      [LIST]: { body: [{ ...LOTUS, frames: LOTUS.frames.map((f) => ({ ...f, stand })) }] },
      'POST /store/honeycomb/quotes/': { status: 201, body: PRICED },
      'POST /store/cart/': { status: 201, body: { lines: [], total: '0', can_checkout: false } },
    })
    const user = userEvent.setup()
    render(<App />)
    const card = await screen.findByRole('group', { name: 'Goes well with' })
    await user.click(within(card).getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Order this design' }))
    await user.click(await screen.findByRole('button', { name: 'Add the piece and the desk stand to the cart' }))
    await screen.findByText(/Added to your cart/)
    expect(screen.queryByRole('form', { name: 'Checkout' })).not.toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/store/cart/' && c.method === 'POST').map((c) => c.body))
      .toEqual([{ quote: TOKEN }, { product: 'STAND-3-P', qty: 1 }])
  })

  it('in stock, a frame goes to the cart with no wait said, and the stand with it (#361)', async () => {
    window.history.pushState(null, '', '/designs/honeycomb/4')
    const stand = { sku: 'STAND-1-P', name: 'Desk stand – Small', price: '249.00', image_url: null }
    const { calls } = mockApi({
      [LIST]: { body: [{ ...LOTUS, print_days: 9, frames: [
        { ...LOTUS.frames[0], stand, stock: { sku: 'HCD-4-1', available: 2 } }, LOTUS.frames[1]] }] },
      'POST /store/cart/': { status: 201, body: { lines: [], total: '0', can_checkout: false } },
    })
    const user = userEvent.setup()
    render(<App />)
    await screen.findByRole('group', { name: 'Goes well with' })
    expect(screen.queryByText(/Out of stock/)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Order this design' })).not.toBeInTheDocument()
    await user.click(within(screen.getByRole('group', { name: 'Goes well with' })).getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Add the piece and the desk stand to the cart' }))
    await screen.findByText(/Added to your cart/)
    expect(calls.filter((c) => c.path === '/store/cart/' && c.method === 'POST').map((c) => c.body))
      .toEqual([{ product: 'HCD-4-1', qty: 1 }, { product: 'STAND-1-P', qty: 1 }])
    // the other frame has none: printed to order, the wait said
    await user.click(screen.getByRole('radio', { name: /Large/ }))
    expect(screen.getByText(/Out of stock: printed to order, ships within 9 days/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Order this design' })).toBeInTheDocument()
  })

  it('a reload keeps the desk stand chosen, and it can be dropped (#340)', async () => {
    window.sessionStorage.setItem('msm.store.honeycombDesign',
      JSON.stringify({ token: TOKEN, design: 4, name: 'Lotus', frame: 'Large hexagon', stand: 'STAND-3-P' }))
    window.history.pushState(null, '', '/designs/honeycomb/4')
    mockApi({ [LIST]: { body: [LOTUS] }, [`GET /store/honeycomb/quotes/${TOKEN}/`]: { body: PRICED } })
    const user = userEvent.setup()
    render(<App />)
    expect(await screen.findByRole('button', { name: 'Add the piece and the desk stand to the cart' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Order it without the stand' }))
    expect(await screen.findByRole('form', { name: 'Checkout' })).toBeInTheDocument()
    expect(JSON.parse(window.sessionStorage.getItem('msm.store.honeycombDesign')!).stand).toBeNull()
  })

  it('a reload goes back to the checkout of the design being ordered', async () => {
    window.sessionStorage.setItem('msm.store.honeycombDesign',
      JSON.stringify({ token: TOKEN, design: 4, name: 'Lotus', frame: 'Large hexagon' }))
    window.history.pushState(null, '', '/designs/honeycomb/4')
    const { calls } = mockApi({ [LIST]: { body: [LOTUS] }, [`GET /store/honeycomb/quotes/${TOKEN}/`]: { body: PRICED } })
    render(<App />)
    expect(await screen.findByRole('form', { name: 'Checkout' })).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('an order for a design taken off sale since can still be finished', async () => {
    window.sessionStorage.setItem('msm.store.honeycombDesign',
      JSON.stringify({ token: TOKEN, design: 4, name: 'Lotus', frame: 'Large hexagon' }))
    window.history.pushState(null, '', '/designs/honeycomb/4')
    mockApi({ [LIST]: { body: [] }, [`GET /store/honeycomb/quotes/${TOKEN}/`]: { body: { ...PRICED, status: 'ordered' } } })
    render(<App />)
    expect(await screen.findByRole('form', { name: 'Checkout' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'Lotus' })).toBeInTheDocument()
  })

  it('says when the design has gone off sale in that frame', async () => {
    window.history.pushState(null, '', '/designs/honeycomb/4')
    mockApi({
      [LIST]: { body: [LOTUS] },
      'POST /store/honeycomb/quotes/': apiError(404, 'not_found', 'This design is not on sale in that frame.'),
    })
    const user = userEvent.setup()
    render(<App />)
    await user.click(await screen.findByRole('button', { name: 'Order this design' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('no longer on sale in that frame')
  })

  it('a link to a design no longer on sale says so', async () => {
    window.history.pushState(null, '', '/designs/honeycomb/99')
    mockApi({ [LIST]: { body: [LOTUS] } })
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'This design is not on sale' })).toBeInTheDocument()
  })

  it('a Trending link opens a lithophane design straight away', async () => {
    window.history.pushState(null, '', '/designs/lithophane?d=9')
    mockApi({
      'GET /store/designs/': { body: [{ id: 9, name: 'Starry night', description: '', image_url: '/media/s.png',
        sizes: [{ size: { id: 2, name: '10 x 15 cm', width_mm: '100.0', height_mm: '150.0', orientation: 'portrait',
          addon_name: '' }, price: '499.00' }] }] },
      'GET /store/lithophane/options/': { body: { currency: 'INR', turnaround_days: 7, sizes: [] } },
    })
    render(<App />)
    expect(await screen.findByRole('heading', { level: 1, name: 'Starry night' })).toBeInTheDocument()
    expect(window.location.search).toBe('') // used once
  })
})
