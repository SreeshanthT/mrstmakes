import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Customer, Order, OrderDetail } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PACKING, SUPPORT, renderApp } from '../../test/render'

const ANU: Customer = {
  id: 5, name: 'Anu', phone: '9800000000', email: 'anu@example.com', address_json: { line1: '12 MG Road', city: 'Kochi' },
  source_channel: null, active: true, has_account: true, orders_count: 2, last_order_at: '2026-12-01T05:00:00Z',
}
const BIJU: Customer = { ...ANU, id: 6, name: 'Biju', email: '', has_account: false, orders_count: 0, last_order_at: null }
const ORDER: Order = {
  id: 7, order_no: 'MST-10003', channel: 1, channel_code: 'website', channel_order_ref: 'C1', customer: 5,
  customer_name: 'Anu', status: 'shipped', subtotal: '899.00', shipping_fee: '60.00', gst_amount: '0.00', total: '959.00',
  payment_status: 'paid', placed_at: '2026-11-30T05:00:00Z', created_at: '2026-11-30T05:00:00Z', updated_at: '2026-11-30T05:00:00Z',
}

describe('customers', () => {
  it('lists customers with their orders and account, and sends the tab and the search', async () => {
    const { calls } = mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /customers/': { body: page([ANU, BIJU]) } })
    const { user } = renderApp('/customers', { token: 't' })
    const anu = (await screen.findByRole('link', { name: 'Anu' })).closest('tr')!
    expect(within(anu).getByText('Yes')).toBeInTheDocument()
    expect(within(anu).getByText('2')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/customers/')?.query.get('active')).toBeNull() // All

    await user.click(screen.getByRole('link', { name: 'With store account' }))
    await user.type(screen.getByLabelText('Search customers'), 'anu')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    const last = calls.filter((c) => c.path === '/customers/').at(-1)!
    expect([last.query.get('has_account'), last.query.get('search')]).toEqual(['true', 'anu'])
  })

  it('shows a customer with their orders and saves only what changed', async () => {
    const NEW = { ...ANU, orders_count: 0, last_order_at: null }
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /customers/5/': { body: NEW },
      'GET /orders/': { body: page([ORDER]) },
      'PATCH /customers/5/': (call) => ({ body: { ...NEW, ...(call.body as object) } }),
    })
    const { user } = renderApp('/customers/5', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'Anu' })).toBeInTheDocument()
    expect(screen.getByText('12 MG Road, Kochi')).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'MST-10003' })).toHaveAttribute('href', '/orders/7')
    expect(calls.find((c) => c.path === '/orders/')?.query.get('customer')).toBe('5')

    await user.click(screen.getByRole('button', { name: 'Edit' }))
    const form = screen.getByRole('group', { name: 'Edit customer' })
    await user.clear(within(form).getByLabelText('Phone'))
    await user.type(within(form).getByLabelText('Phone'), '9811111111')
    await user.clear(within(form).getByLabelText('City'))
    await user.click(within(form).getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('9811111111')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ phone: '9811111111', address_json: { line1: '12 MG Road' } })
  })

  it('lets a customer with orders change only Active', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /customers/5/': { body: ANU },
      'GET /orders/': { body: { count: 30, next: '/orders/?page=2', previous: null, results: [ORDER] } },
      'PATCH /customers/5/': (call) => ({ body: { ...ANU, ...(call.body as object) } }),
    })
    const { user } = renderApp('/customers/5', { token: 't' })
    expect(await screen.findByText('The newest 1 of 30 orders.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Edit' }))
    const form = screen.getByRole('group', { name: 'Edit customer' })
    expect(within(form).queryByLabelText('Phone')).not.toBeInTheDocument()
    expect(within(form).getByText(/add a new customer/)).toBeInTheDocument()
    await user.click(within(form).getByLabelText(/Active/))
    await user.click(within(form).getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Inactive')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ active: false })
  })

  it('shows an edit refused by the API under its field', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /customers/5/': { body: { ...ANU, orders_count: 0 } },
      'GET /orders/': { body: page([]) },
      'PATCH /customers/5/': apiError(400, 'validation_error', 'Invalid input', { email: ['Enter a valid email address.'] }),
    })
    const { user } = renderApp('/customers/5', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit' }))
    await user.type(screen.getByLabelText('Email'), 'x')
    await user.click(screen.getByRole('button', { name: 'Save' }))
    expect(await screen.findByText('Enter a valid email address.')).toBeInTheDocument()
  })

  it('keeps Customers away from Packing, who has no view_customer', async () => {
    mockApi({ 'GET /me/': { body: PACKING }, 'GET /orders/': { body: page([]) } })
    renderApp('/customers', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /^Customers$/ })).not.toBeInTheDocument()
  })

  it('links the order page to its customer', async () => {
    const detail: OrderDetail = { ...ORDER, items: [], shipments: [] }
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /orders/7/': { body: detail }, 'GET /lithophane/': { body: page([]) } })
    renderApp('/orders/7', { token: 't' })
    expect(await screen.findByRole('link', { name: 'Anu' })).toHaveAttribute('href', '/customers/5')
  })
})

describe('customer without change permission', () => {
  it('offers no Edit', async () => {
    const VIEWER = { id: 9, username: 'viewer', role: 'Custom', permissions: ['sales.view_customer', 'sales.view_salesorder'] }
    mockApi({ 'GET /me/': { body: VIEWER }, 'GET /customers/6/': { body: BIJU }, 'GET /orders/': { body: page([]) } })
    renderApp('/customers/6', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'Biju' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
    expect(await screen.findByText('No orders yet.')).toBeInTheDocument()
  })
})
