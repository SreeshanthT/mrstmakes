import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Checkout } from '../../api/orders'
import { apiError, mockApi } from '../../test/api'
import { pay } from '../../razorpay'
import { readSavedQuote, saveQuote } from '../Create/quoteSession'
import CheckoutForm from './CheckoutForm'
import { cleanPhone, validate, EMPTY } from './validate'

vi.mock('../../razorpay', () => ({ pay: vi.fn() }))
const payMock = vi.mocked(pay)

const QUOTE = '6c7d3e2a-1f4b-4e0a-9d6f-8a1b2c3d4e5f'
const ORDER_TOKEN = '0b9f2c1e-3d4a-4b5c-8d6e-7f8091a2b3c4'
const CHECKOUT: Checkout = {
  order_no: 'MST-10001', public_token: ORDER_TOKEN, status: 'new', payment_status: 'pending', total: '349.00',
  razorpay_order_id: 'order_RZP1', key_id: 'rzp_test_abc', amount: 34900, currency: 'INR',
  prefill: { name: 'Anu Thomas', email: 'anu@example.com', contact: '9847012345' },
}

beforeEach(() => {
  window.history.pushState(null, '', '/')
  window.sessionStorage.clear()
  payMock.mockReset()
})
afterEach(() => vi.unstubAllGlobals())

async function fill(user: ReturnType<typeof userEvent.setup>, over: Record<string, string> = {}) {
  const values: Record<string, string> = {
    'Full name': 'Anu Thomas', 'Mobile number': '+91 98470 12345', Email: 'anu@example.com',
    Address: '12 MG Road', 'City or town': 'Kochi', 'PIN code': '682011', ...over,
  }
  for (const [label, value] of Object.entries(values)) if (value) await user.type(screen.getByLabelText(label), value)
  await user.selectOptions(screen.getByLabelText('State'), 'Kerala')
}

function renderForm() {
  const user = userEvent.setup()
  render(<CheckoutForm quoteToken={QUOTE} price="349.00" sizeName="10 x 15 cm" />)
  return user
}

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
    expect(calls).toHaveLength(0)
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
    expect(calls[0].body).toEqual({
      quote: QUOTE, name: 'Anu Thomas', phone: '9847012345', email: 'anu@example.com',
      address: { line1: '12 MG Road', line2: '', city: 'Kochi', state: 'Kerala', pin: '682011' },
      photo_consent: true, turnstile_token: 'test-pass',
    })
    expect(payMock).toHaveBeenCalledWith(CHECKOUT, 'Lithophane 10 x 15 cm')
    expect(readSavedQuote()).toBeNull()
  })

  it('keeps the order when the window is closed, and Pay now opens it again', async () => {
    const { calls } = mockApi({ 'POST /store/orders/': { status: 201, body: CHECKOUT } })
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
      { email: ['Enter a valid email address.'], address: { pin: ['A 6-digit PIN code.'] } }) })
    const user = renderForm()
    await fill(user)
    await user.click(screen.getByRole('checkbox'))
    await user.click(screen.getByRole('button', { name: /Pay/ }))
    expect(await screen.findByText('Enter a valid email address.')).toBeInTheDocument()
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

describe('checkout checks', () => {
  it('cleans phone numbers like the server', () => {
    for (const raw of ['9847012345', '+919847012345', '09847012345', '98470-12345', '+91 98470 12345'])
      expect(cleanPhone(raw)).toBe('9847012345')
    for (const raw of ['12345', '5847012345', '+1 202 555 0100']) expect(cleanPhone(raw)).toBeNull()
  })

  it('needs every required field', () => {
    expect(Object.keys(validate(EMPTY)).sort()).toEqual(
      ['city', 'consent', 'email', 'line1', 'name', 'phone', 'pin', 'state'])
  })
})
