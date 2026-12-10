import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAccount } from '../../api/account'
import { addToCart, readLocal } from '../../api/cart'
import { mockApi } from '../../test/api'
import CartPage from './CartPage'

vi.mock('../../turnstile', () => ({ turnstileToken: vi.fn(async () => 'test-pass') }))
vi.mock('../../razorpay', () => ({ pay: vi.fn(async () => 'paid') }))

const ME = { email: 'anu@example.com', name: '', phone: '', has_password: false }
const LINE = { id: 1, kind: 'product' as const, sku: 'DSK-001', name: 'Desk dino', detail: '', image_url: null, qty: 2,
  available: 3, unit_price: '499.00', line_total: '998.00', problem: null, price_changed: null }

afterEach(() => window.localStorage.clear())

describe('the cart (#339)', () => {
  it('lists the lines, changes a quantity and orders the whole cart', async () => {
    setAccount(ME)
    const { calls } = mockApi({
      'GET /store/cart/': { body: { lines: [LINE], total: '998.00', can_checkout: true } },
      'PATCH /store/cart/1/': { body: { lines: [{ ...LINE, qty: 1, line_total: '499.00' }], total: '499.00', can_checkout: true } },
      'GET /store/payment/': { body: { mode: 'offline', whatsapp: '', instagram: '' } },
      'POST /store/cart/checkout/': { status: 201, body: { order_no: 'MST-10009', public_token: '0b9f2c1e-3d4a-4b5c-8d6e-7f8091a2b3c4',
        status: 'new', payment_status: 'pending', total: '499.00', payment_mode: 'offline', contact: { whatsapp: '', instagram: '' },
        razorpay_order_id: '', key_id: '', amount: 49900, currency: 'INR', prefill: { name: 'Anu', email: 'anu@example.com', contact: '9847012345' } } },
    })
    const user = userEvent.setup()
    render(<CartPage />)
    const lines = await screen.findByRole('list', { name: 'In your cart' })
    expect(lines).toHaveTextContent('Desk dino')
    await user.selectOptions(within(lines).getByLabelText(/Quantity of Desk dino/), '1')
    await waitFor(() => expect(screen.getByText('₹499', { selector: '.estimate-price *, .estimate-price' })).toBeInTheDocument())
    for (const [label, value] of [['Full name', 'Anu Thomas'], ['Mobile number', '9847012345'], ['Address', '12 MG Road'],
      ['City or town', 'Kochi'], ['PIN code', '682011']]) await user.type(screen.getByLabelText(label), value)
    await user.selectOptions(screen.getByLabelText('State'), 'Kerala')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Place order/ }))
    await waitFor(() => expect(calls.some((c) => c.path === '/store/cart/checkout/')).toBe(true))
    const body = calls.find((c) => c.path === '/store/cart/checkout/')!.body as Record<string, unknown>
    expect(body).not.toHaveProperty('quote')
    expect(body.name).toBe('Anu Thomas')
  })

  it("links a design printed ahead to the design's page, a shop product to the shop (#361)", async () => {
    setAccount(ME)
    mockApi({ 'GET /store/cart/': { body: { lines: [LINE, { ...LINE, id: 2, sku: 'HCD-4-1', name: 'Lotus – Small frame',
      link: '/designs/honeycomb/4' }], total: '1996.00', can_checkout: true } } })
    render(<CartPage />)
    expect(await screen.findByRole('link', { name: 'Lotus – Small frame' })).toHaveAttribute('href', '/designs/honeycomb/4')
    expect(screen.getByRole('link', { name: 'Desk dino' })).toHaveAttribute('href', '/shop/DSK-001')
  })

  it('shows a line that cannot be ordered and offers no checkout', async () => {
    setAccount(ME)
    mockApi({ 'GET /store/cart/': { body: { lines: [{ ...LINE, problem: 'Only 1 left.', price_changed: '449.00' }],
      total: '0', can_checkout: false } } })
    render(<CartPage />)
    expect(await screen.findByText('Only 1 left.')).toBeInTheDocument()
    expect(screen.getByText(/The price changed from ₹449/)).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'Checkout' })).not.toBeInTheDocument()
  })

  it('keeps a signed-out cart in the browser and moves it into the account at sign-in', async () => {
    setAccount(null)
    await addToCart({ product: 'DSK-001', qty: 1 }, false)
    await addToCart({ product: 'DSK-001', qty: 2 }, false)
    expect(readLocal()).toEqual([{ product: 'DSK-001', qty: 3 }])
    const { calls } = mockApi({ 'POST /store/cart/merge/': { body: { lines: [LINE], total: '998.00', can_checkout: true } },
      'GET /store/cart/': { body: { lines: [LINE], total: '998.00', can_checkout: true } } })
    render(<CartPage />)
    expect(screen.getByText(/DSK-001 × 3/)).toBeInTheDocument()
    setAccount(ME)
    await waitFor(() => expect(calls.some((c) => c.path === '/store/cart/merge/')).toBe(true))
    expect(calls.find((c) => c.path === '/store/cart/merge/')!.body).toEqual({ lines: [{ product: 'DSK-001', qty: 3 }] })
    await waitFor(() => expect(readLocal()).toEqual([]))
  })

  it('asks to use the photo when a line is made from one, and shows the cart again after a refusal', async () => {
    setAccount(ME)
    let total = '998.00'
    const { calls } = mockApi({
      'GET /store/cart/': () => ({ body: { lines: [{ ...LINE, line_total: total }], total, can_checkout: true, photo: true } }),
      'GET /store/payment/': { body: { mode: 'offline', whatsapp: '', instagram: '' } },
      'POST /store/cart/checkout/': () => {
        total = '1098.00'
        return { status: 409, body: { error: { code: 'price_changed', message: 'A price in your cart changed.', fields: { total } } } }
      },
    })
    const user = userEvent.setup()
    render(<CartPage />)
    expect(await screen.findByText(/You may use my photo to make this piece/)).toBeInTheDocument()
    for (const [label, value] of [['Full name', 'Anu Thomas'], ['Mobile number', '9847012345'], ['Address', '12 MG Road'],
      ['City or town', 'Kochi'], ['PIN code', '682011']]) await user.type(screen.getByLabelText(label), value)
    await user.selectOptions(screen.getByLabelText('State'), 'Kerala')
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Place order/ }))
    await waitFor(() => expect(calls.filter((c) => c.path === '/store/cart/' && c.method === 'GET').length).toBeGreaterThan(1))
    expect((calls.find((c) => c.path === '/store/cart/checkout/')!.body as { total: string }).total).toBe('998.00')
    expect(await screen.findByRole('button', { name: /Place order: ₹1,098/ })).toBeInTheDocument()
  })
})
