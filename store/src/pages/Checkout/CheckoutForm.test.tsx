import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setAccount } from '../../api/account'
import type { Checkout } from '../../api/orders'
import { apiError, mockApi } from '../../test/api'
import { pay } from '../../razorpay'
import { readSavedQuote, saveQuote } from '../Create/quoteSession'
import { readPlaced, savePlaced } from './checkoutSession'
import CheckoutForm from './CheckoutForm'
import { cleanPhone, validate, EMPTY } from './validate'

vi.mock('../../razorpay', () => ({ pay: vi.fn() }))
vi.mock('../../turnstile', () => ({ turnstileToken: vi.fn(async () => 'test-pass') }))
const payMock = vi.mocked(pay)

const QUOTE = '6c7d3e2a-1f4b-4e0a-9d6f-8a1b2c3d4e5f'
const ORDER_TOKEN = '0b9f2c1e-3d4a-4b5c-8d6e-7f8091a2b3c4'
const CHECKOUT: Checkout = {
  order_no: 'MST-10001', public_token: ORDER_TOKEN, status: 'new', payment_status: 'pending', total: '349.00',
  payment_mode: 'razorpay', contact: { whatsapp: '', instagram: '' },
  razorpay_order_id: 'order_RZP1', key_id: 'rzp_test_abc', amount: 34900, currency: 'INR',
  prefill: { name: 'Anu Thomas', email: 'anu@example.com', contact: '9847012345' },
}

const ACCOUNT = { email: 'anu@example.com', name: '', phone: '', has_password: false }

beforeEach(() => {
  setAccount(ACCOUNT) // ordering needs a signed-in account (#337)
  window.history.pushState(null, '', '/')
  window.sessionStorage.clear()
  payMock.mockReset()
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

async function fill(user: ReturnType<typeof userEvent.setup>, over: Record<string, string> = {}) {
  const values: Record<string, string> = {
    'Full name': 'Anu Thomas', 'Mobile number': '+91 98470 12345',
    Address: '12 MG Road', 'City or town': 'Kochi', 'PIN code': '682011', ...over,
  }
  for (const [label, value] of Object.entries(values)) if (value) await user.type(screen.getByLabelText(label), value)
  await user.selectOptions(screen.getByLabelText('State'), 'Kerala')
}

function renderForm(onStartAgain?: () => void) {
  const user = userEvent.setup()
  render(<CheckoutForm quoteToken={QUOTE} price="349.00" sizeName="10 x 15 cm" onStartAgain={onStartAgain} />)
  return user
}

const VALUES = { name: 'Anu Thomas', phone: '9847012345', line1: '12 MG Road', line2: '',
  city: 'Kochi', state: 'Kerala', pin: '682011', consent: true }

describe('checkout form', () => {
  it('checks the details and consent before sending anything', async () => {
    const { calls } = mockApi({})
    const user = renderForm()
    await user.type(screen.getByLabelText('Mobile number'), '12345')
    await user.type(screen.getByLabelText('PIN code'), '0123')
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    expect(screen.getByText('Please enter your name.')).toBeInTheDocument()
    expect(screen.getByText('Please enter a 10-digit Indian mobile number.')).toBeInTheDocument()
    expect(screen.getByText('Please enter a 6-digit PIN code.')).toBeInTheDocument()
    expect(screen.getByText('Please choose your state.')).toBeInTheDocument()
    expect(screen.getByText(/Please agree so we can use your photo/)).toBeInTheDocument()
    expect(screen.getByLabelText('Full name')).toHaveAttribute('aria-invalid', 'true')
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0)
  })

  it('places the order, opens the payment window and goes to the order page once paid', async () => {
    saveQuote({ token: QUOTE, sizeId: 2 })
    const { calls } = mockApi({ 'POST /store/orders/': { status: 201, body: CHECKOUT } })
    payMock.mockResolvedValue('paid')
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: 'Pay ₹349' }))
    await waitFor(() => expect(window.location.pathname).toBe(`/orders/${ORDER_TOKEN}`))
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      quote: QUOTE, name: 'Anu Thomas', phone: '9847012345',
      address: { line1: '12 MG Road', line2: '', city: 'Kochi', state: 'Kerala', pin: '682011' },
      photo_consent: true, turnstile_token: 'test-pass',
    })
    expect(payMock).toHaveBeenCalledWith(CHECKOUT, 'Lithophane 10 x 15 cm')
    expect(readSavedQuote()).toBeNull()
  })

  it('keeps the order when the window is closed, and Pay now opens it again', async () => {
    const { calls } = mockApi({
      'POST /store/orders/': { status: 201, body: CHECKOUT },
      [`GET /store/orders/${ORDER_TOKEN}/`]: { body: { order_no: 'MST-10001', status: 'new',
        payment_status: 'pending', total: '349.00', placed_at: '2026-12-02T10:00:00Z' } },
    })
    payMock.mockResolvedValueOnce('dismissed').mockResolvedValueOnce('paid')
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    expect(await screen.findByText(/Payment not completed/)).toBeInTheDocument()
    expect(screen.getByText('MST-10001')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Pay now' }))
    await waitFor(() => expect(window.location.pathname).toBe(`/orders/${ORDER_TOKEN}`))
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1) // the same order, not a new one
    expect(payMock).toHaveBeenCalledTimes(2)
  })

  it('says so when the payment fails', async () => {
    mockApi({ 'POST /store/orders/': { status: 201, body: CHECKOUT } })
    payMock.mockResolvedValue('failed')
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    expect(await screen.findByText(/did not go through/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Pay now' })).toBeInTheDocument()
  })

  it('goes to the order page when it is already paid', async () => {
    mockApi({ 'POST /store/orders/': apiError(409, 'already_paid', 'This order is already paid',
      { public_token: ORDER_TOKEN }) })
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    await waitFor(() => expect(window.location.pathname).toBe(`/orders/${ORDER_TOKEN}`))
    expect(payMock).not.toHaveBeenCalled()
  })

  it('asks the customer to contact us when the quote is ordered with other details', async () => {
    mockApi({ 'POST /store/orders/': apiError(409, 'order_exists',
      'This quote is already ordered with other details. Please contact us to change them.') })
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Please contact us')
  })

  it('shows the server field errors under their fields', async () => {
    mockApi({ 'POST /store/orders/': apiError(400, 'validation_error', 'Some fields are not valid.',
      { name: ['This field may not be blank.'], address: { pin: ['A 6-digit PIN code.'] } }) })
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    expect(await screen.findByText('This field may not be blank.')).toBeInTheDocument()
    expect(screen.getByText('A 6-digit PIN code.')).toBeInTheDocument()
    expect(payMock).not.toHaveBeenCalled()
  })

  it('without a payment key in development goes straight to the order page', async () => {
    mockApi({ 'POST /store/orders/': { status: 201, body: { ...CHECKOUT, key_id: '' } } })
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    await waitFor(() => expect(window.location.pathname).toBe(`/orders/${ORDER_TOKEN}`))
    expect(payMock).not.toHaveBeenCalled()
  })
})

describe('paying later', () => {
  it('Pay now goes to the order page when it was paid meanwhile, without opening the window', async () => {
    mockApi({
      'POST /store/orders/': { status: 201, body: CHECKOUT },
      [`GET /store/orders/${ORDER_TOKEN}/`]: { body: { order_no: 'MST-10001', status: 'in_production',
        payment_status: 'paid', total: '349.00', placed_at: '2026-12-02T10:00:00Z' } },
    })
    payMock.mockResolvedValueOnce('dismissed')
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    await user.click(await screen.findByRole('button', { name: 'Pay now' }))
    await waitFor(() => expect(window.location.pathname).toBe(`/orders/${ORDER_TOKEN}`))
    expect(payMock).toHaveBeenCalledTimes(1)
    expect(readPlaced(QUOTE)).toBeNull()
  })

  it('a cancelled order offers a new quote', async () => {
    savePlaced({ quoteToken: QUOTE, checkout: CHECKOUT, values: VALUES })
    mockApi({ [`GET /store/orders/${ORDER_TOKEN}/`]: { body: { order_no: 'MST-10001', status: 'cancelled',
      payment_status: 'pending', total: '349.00', placed_at: '2026-12-02T10:00:00Z' } } })
    const startAgain = vi.fn()
    const user = renderForm(startAgain)
    await user.click(screen.getByRole('button', { name: 'Pay now' }))
    expect(await screen.findByText(/cancelled because it was not paid in time/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Start a new quote' }))
    expect(startAgain).toHaveBeenCalled()
    expect(payMock).not.toHaveBeenCalled()
  })

  it('after a reload the placed order is offered for payment, not the form again', async () => {
    savePlaced({ quoteToken: QUOTE, checkout: CHECKOUT, values: VALUES })
    mockApi({ [`GET /store/orders/${ORDER_TOKEN}/`]: { body: { order_no: 'MST-10001', status: 'new',
      payment_status: 'pending', total: '349.00', placed_at: '2026-12-02T10:00:00Z' } } })
    payMock.mockResolvedValue('paid')
    const user = renderForm()
    expect(screen.queryByRole('form', { name: 'Checkout' })).not.toBeInTheDocument()
    expect(screen.getByText('MST-10001')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Pay now' }))
    await waitFor(() => expect(window.location.pathname).toBe(`/orders/${ORDER_TOKEN}`))
    expect(payMock).toHaveBeenCalledWith(CHECKOUT, 'Lithophane 10 x 15 cm')
  })

  it('a saved order of another quote is ignored', () => {
    savePlaced({ quoteToken: 'another-quote', checkout: CHECKOUT, values: VALUES })
    renderForm()
    expect(screen.getByRole('form', { name: 'Checkout' })).toBeInTheDocument()
  })
})

describe('errors', () => {
  it('an expired quote offers a new one', async () => {
    mockApi({ 'POST /store/orders/': apiError(409, 'quote_expired', 'This quote has expired; start a new one') })
    const startAgain = vi.fn()
    const user = renderForm(startAgain)
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    await user.click(await screen.findByRole('button', { name: 'Start a new quote' }))
    expect(startAgain).toHaveBeenCalled()
  })

  it('a gateway outage can be tried again, and the second try places the order', async () => {
    let n = 0
    mockApi({ 'POST /store/orders/': () => (n++ === 0
      ? apiError(502, 'payment_unavailable', 'Online payment is not available right now. Please try again.')
      : { status: 200, body: CHECKOUT }) })
    payMock.mockResolvedValue('paid')
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('not available right now')
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    await waitFor(() => expect(window.location.pathname).toBe(`/orders/${ORDER_TOKEN}`))
  })

  it('a production build without a payment key refuses clearly', async () => {
    vi.stubEnv('DEV', false)
    mockApi({ 'POST /store/orders/': { status: 201, body: { ...CHECKOUT, key_id: '' } } })
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Online payment is not set up yet')
    expect(window.location.pathname).toBe('/')
  })

  it('moves focus to the first field to fix', async () => {
    mockApi({})
    const user = renderForm()
    await user.type(screen.getByLabelText('Full name'), 'Anu')
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    await waitFor(() => expect(screen.getByLabelText('Mobile number')).toHaveFocus())
    expect(screen.getByRole('alert')).toHaveTextContent('Please check the highlighted details.')
  })
})

describe('checkout and the account (#337)', () => {
  it('asks a signed-out customer to sign in first, by an emailed code', async () => {
    setAccount(null)
    const { calls } = mockApi({
      'POST /store/account/code/': { body: { sent: true } },
      'POST /store/account/verify/': { body: { account: ACCOUNT } },
    })
    const user = renderForm()
    expect(screen.getByRole('region', { name: 'Sign in to order' })).toBeInTheDocument()
    expect(screen.queryByLabelText('Full name')).not.toBeInTheDocument()
    await user.type(screen.getByLabelText('Email'), 'anu@example.com')
    await user.click(screen.getByRole('button', { name: 'Email me a code' }))
    await user.type(await screen.findByLabelText('Code'), '123456')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByLabelText('Full name')).toBeInTheDocument()  // signed in: the form
    expect(screen.getByText(/Ordering as anu@example.com/)).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/store/account/verify/')!.body).toEqual({ email: 'anu@example.com', code: '123456' })
  })

  it('fills the form from the default saved address and can switch to a new one', async () => {
    mockApi({ 'GET /store/account/addresses/': { body: [
      { id: 4, name: 'Office', phone: '9847000000', is_default: false,
        address: { line1: '1 Infopark', line2: '', city: 'Kakkanad', state: 'Kerala', pin: '682042' } },
      { id: 3, name: 'Anu Thomas', phone: '9847012345', is_default: true,
        address: { line1: '12 MG Road', line2: '', city: 'Kochi', state: 'Kerala', pin: '682011' } },
    ] } })
    const user = renderForm()
    await waitFor(() => expect(screen.getByLabelText('Full name')).toHaveValue('Anu Thomas'))
    expect(screen.getByLabelText('Saved address')).toHaveValue('3')
    await user.selectOptions(screen.getByLabelText('Saved address'), '4')
    expect(screen.getByLabelText('City or town')).toHaveValue('Kakkanad')
    await user.selectOptions(screen.getByLabelText('Saved address'), '')
    expect(screen.getByLabelText('Full name')).toHaveValue('')
  })
})

describe('checkout checks', () => {
  it('cleans phone numbers like the server', () => {
    for (const raw of ['9847012345', '+919847012345', '09847012345', '98470-12345', '+91 98470 12345'])
      expect(cleanPhone(raw)).toBe('9847012345')
    for (const raw of ['12345', '5847012345', '+1 202 555 0100']) expect(cleanPhone(raw)).toBeNull()
  })

  it('needs every required field', () => {
    expect(Object.keys(validate(EMPTY)).sort()).toEqual(
      ['city', 'consent', 'line1', 'name', 'phone', 'pin', 'state'])
  })

  it('in offline mode places the order and goes to the order page, with no payment window', async () => {
    mockApi({
      'GET /store/payment/': { body: { mode: 'offline', whatsapp: '919876543210', instagram: 'mrstmakes' } },
      'POST /store/orders/': { status: 201, body: { ...CHECKOUT, payment_mode: 'offline', razorpay_order_id: '',
        key_id: '', contact: { whatsapp: '919876543210', instagram: 'mrstmakes' } } },
    })
    saveQuote({ token: QUOTE, size: 2 } as never)
    const user = renderForm()
    const button = await screen.findByRole('button', { name: 'Place order: ₹349' })
    expect(screen.getByText(/we message you on WhatsApp with the UPI or bank details/)).toBeInTheDocument()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(button)
    await waitFor(() => expect(window.location.pathname).toBe(`/orders/${ORDER_TOKEN}`))
    expect(payMock).not.toHaveBeenCalled()
    expect(readPlaced(QUOTE)).toBeNull()
  })
})
