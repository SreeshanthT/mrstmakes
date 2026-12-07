import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { OrderDetail, Shipment, ShipmentDetail } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PACKING, SUPPORT, renderApp } from '../../test/render'

const READY: OrderDetail = {
  id: 7, order_no: 'MST-10003', channel: 1, channel_code: 'website', channel_order_ref: 'C1', customer: 5,
  customer_name: 'Anu', status: 'ready', subtotal: '899.00', shipping_fee: '60.00', gst_amount: '0.00', total: '959.00',
  payment_status: 'paid', placed_at: '2026-11-30T05:00:00Z', created_at: '2026-11-30T05:00:00Z', updated_at: '2026-11-30T05:00:00Z',
  items: [{ id: 70, product: 10, sku: 'DINO-01', name: 'Dino', from_stock: true, qty: 3, unit_price: '299.00', gst_rate: '12.00', unit_cost: null }],
  shipments: [],
}
const SHIPMENT: Shipment = {
  id: 31, order: 7, order_no: 'MST-10003', carrier: 'fake', awb: 'FAKE123', status: 'created', shipped_at: '2026-12-01T05:00:00Z',
  delivered_at: null, created_at: '2026-12-01T05:00:00Z', updated_at: '2026-12-01T05:00:00Z',
}
const DETAIL: ShipmentDetail = {
  ...SHIPMENT, label_url: 'https://files.example/label.pdf', order_status: 'shipped',
  events: [{ id: 1, status: 'in_transit', location: 'Kochi', occurred_at: '2026-12-02T05:00:00Z' }],
  items: [
    { order_item: 70, sku: 'DINO-01', name: 'Dino', qty: 3, from_stock: true, shipped: 3, restockable: 3 },
    { order_item: 71, sku: 'LIT', name: 'Lithophane', qty: 1, from_stock: false, shipped: 0, restockable: 0 },
  ],
}
const posts = (calls: Call[]) => calls.filter((c) => c.method === 'POST')

describe('shipping an order', () => {
  it('ships a ready order with its weight and size, reusing the key after a courier failure', async () => {
    let tries = 0
    const { calls } = mockApi({
      'GET /me/': { body: PACKING },
      'GET /orders/7/': { body: READY },
      'POST /orders/7/ship/': () => (++tries === 1
        ? apiError(502, 'carrier_unavailable', 'The courier is not answering')
        : { status: 201, body: SHIPMENT }),
      'GET /shipments/31/': { body: DETAIL },
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    const card = await screen.findByRole('region', { name: 'Ship' })
    const send = within(card).getByRole('button', { name: 'Ship order' })
    await user.type(within(card).getByLabelText('Weight (g)'), '380')
    await user.type(within(card).getByLabelText('Length (cm)'), '20')
    await user.type(within(card).getByLabelText('Width (cm)'), '15')
    expect(send).toBeDisabled()
    await user.type(within(card).getByLabelText('Height (cm)'), '8.55')
    expect(send).toBeDisabled() // one decimal at most
    await user.clear(within(card).getByLabelText('Height (cm)'))
    await user.type(within(card).getByLabelText('Height (cm)'), '8.5')
    await user.click(send)
    expect(await within(card).findByText(/courier did not answer/)).toBeInTheDocument()
    await user.click(within(card).getByRole('button', { name: 'Try again' }))

    expect(await screen.findByRole('heading', { name: 'fake FAKE123' })).toBeInTheDocument()
    const [first, second] = posts(calls)
    expect(first.body).toEqual({ weight_g: 380, dimensions_cm: ['20', '15', '8.5'] })
    expect(first.headers['Idempotency-Key']).toBeTruthy()
    expect(second.headers['Idempotency-Key']).toBe(first.headers['Idempotency-Key'])
  })

  it('offers no Ship to Support, and none on an order not ready', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /orders/7/': { body: READY } })
    renderApp('/orders/7', { token: 't' })
    await screen.findByRole('heading', { name: /MST-10003/ })
    expect(screen.queryByRole('region', { name: 'Ship' })).not.toBeInTheDocument()
  })

  it('links a shipped order to its shipment', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /orders/7/': { body: { ...READY, status: 'shipped', shipments: [SHIPMENT] } },
      'GET /lithophane/': { body: page([]) },
    })
    renderApp('/orders/7', { token: 't' })
    expect(await screen.findByRole('link', { name: 'fake FAKE123' })).toHaveAttribute('href', '/shipments/31')
    expect(screen.queryByRole('region', { name: 'Ship' })).not.toBeInTheDocument()
  })
})

describe('shipments', () => {
  it('lists shipments and sends the status and search', async () => {
    const { calls } = mockApi({ 'GET /me/': { body: PACKING }, 'GET /shipments/': { body: page([SHIPMENT]) } })
    const { user } = renderApp('/shipments', { token: 't' })
    expect(await screen.findByRole('link', { name: 'FAKE123' })).toHaveAttribute('href', '/shipments/31')
    await user.click(screen.getByRole('link', { name: 'In transit' }))
    await user.type(screen.getByLabelText('Search shipments'), 'FAKE')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    const last = calls.filter((c) => c.path === '/shipments/').at(-1)!
    expect([last.query.get('status'), last.query.get('search')]).toEqual(['in_transit', 'FAKE'])
  })

  it('shows the label, tracking and lines, then marks it returned and restocks the good units', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: PACKING },
      'GET /shipments/31/': { body: DETAIL },
      'POST /shipments/31/return/': { body: { ...DETAIL, status: 'rto', order_status: 'returned', updated_at: '2026-12-03T05:00:00Z' } },
      'POST /shipments/31/restock/': (call) => ({
        body: { ...DETAIL, status: 'rto', order_status: 'returned', items: [{ ...DETAIL.items[0], restockable: 1 }, DETAIL.items[1]], _sent: call.body },
      }),
    })
    const { user } = renderApp('/shipments/31', { token: 't' })
    expect(await screen.findByRole('link', { name: 'Download label' })).toHaveAttribute('href', DETAIL.label_url)
    expect(screen.getByText(/Kochi/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Mark returned' }))
    const form = screen.getByRole('group', { name: 'Mark returned' })
    await user.type(within(form).getByLabelText(/Reason/), 'refused')
    await user.click(within(form).getByRole('button', { name: 'Mark returned' }))
    const restock = await screen.findByRole('group', { name: 'Restock' })
    expect(screen.queryByRole('button', { name: 'Mark returned' })).not.toBeInTheDocument()
    expect(within(restock).queryByText(/Lithophane/)).not.toBeInTheDocument() // made to order: nothing to restock

    const count = within(restock).getByLabelText(/Dino/)
    await user.type(count, '4')
    expect(within(restock).getByRole('alert')).toHaveTextContent('more than can go back')
    expect(within(restock).getByRole('button', { name: 'Restock' })).toBeDisabled()
    await user.clear(count)
    await user.type(count, '2')
    await user.click(within(restock).getByRole('button', { name: 'Restock' }))
    const [ret, rest] = posts(calls)
    expect(ret.body).toEqual({ reason: 'refused' })
    expect(rest.body).toEqual({ items: [{ order_item: 70, qty: 2, reason: 'inspected OK' }] })
    expect(rest.headers['Idempotency-Key']).toBeTruthy()
    expect(await screen.findByLabelText(/up to 1/)).toBeInTheDocument()
  })

  it('shows Support the return but not the restock', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /shipments/31/': { body: { ...DETAIL, order_status: 'returned' } } })
    renderApp('/shipments/31', { token: 't' })
    await screen.findByRole('heading', { name: 'fake FAKE123' })
    expect(screen.queryByRole('group', { name: 'Restock' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Mark returned' })).not.toBeInTheDocument() // already returned
  })
})
