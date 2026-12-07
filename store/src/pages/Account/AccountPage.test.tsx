import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { setAccount } from '../../api/account'
import { mockApi } from '../../test/api'
import AccountPage from './AccountPage'

vi.mock('../../turnstile', () => ({ turnstileToken: vi.fn(async () => 'test-pass') }))

const ME = { email: 'anu@example.com', name: 'Anu', phone: '', has_password: true }

afterEach(() => vi.unstubAllGlobals())

describe('the account page (#337)', () => {
  it('asks again on the next page when the API could not say who is signed in', async () => {
    setAccount(undefined)
    mockApi({})  // the account request fails: shown as signed out
    const first = render(<AccountPage />)
    expect(await screen.findByRole('button', { name: 'Email me a code' })).toBeInTheDocument()
    first.unmount()
    mockApi({ 'GET /store/account/': { body: { account: ME } }, 'GET /store/account/orders/': { body: [] },
      'GET /store/account/addresses/': { body: [] } })
    render(<AccountPage />)
    expect(await screen.findByRole('region', { name: 'Your orders' })).toBeInTheDocument()
  })

  it('signs in with a password', async () => {
    setAccount(null)
    const { calls } = mockApi({ 'POST /store/account/login/': { body: { account: ME } },
      'GET /store/account/orders/': { body: [] }, 'GET /store/account/addresses/': { body: [] } })
    const user = userEvent.setup()
    render(<AccountPage />)
    await user.click(screen.getByRole('button', { name: 'Use my password instead' }))
    await user.type(screen.getByLabelText('Email'), 'anu@example.com')
    await user.type(screen.getByLabelText('Password'), 'lotus-frame-2026')
    await user.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('region', { name: 'Your orders' })).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/store/account/login/')!.body)
      .toEqual({ email: 'anu@example.com', password: 'lotus-frame-2026' })
  })

  it('lists the orders and addresses, and signs out', async () => {
    setAccount(ME)
    const { calls } = mockApi({
      'GET /store/account/orders/': { body: [{ order_no: 'MST-10001', public_token: '0b9f2c1e-3d4a-4b5c-8d6e-7f8091a2b3c4',
        placed_at: '2026-12-01T10:00:00Z', status: 'shipped', payment_status: 'paid', total: '349.00',
        items: [{ name: 'Lithophane', qty: 1 }], shipments: [{ carrier: 'Delhivery', awb: 'AWB1', status: 'in_transit', shipped_at: null }] }] },
      'GET /store/account/addresses/': { body: [{ id: 3, name: 'Anu Thomas', phone: '9847012345', is_default: true,
        address: { line1: '12 MG Road', line2: '', city: 'Kochi', state: 'Kerala', pin: '682011' } }] },
      'POST /store/account/logout/': { body: { account: null } },
    })
    const user = userEvent.setup()
    render(<AccountPage />)
    const orders = await screen.findByRole('region', { name: 'Your orders' })
    await waitFor(() => expect(within(orders).getByRole('link', { name: 'MST-10001' })).toBeInTheDocument())
    expect(orders).toHaveTextContent('Shipped')
    expect(orders).toHaveTextContent('tracking number AWB1')
    expect(await screen.findByText(/12 MG Road, Kochi, Kerala 682011/)).toBeInTheDocument()
    expect(screen.getByLabelText('Current password')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(await screen.findByRole('button', { name: 'Email me a code' })).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/store/account/logout/')).toBe(true)
  })
})
