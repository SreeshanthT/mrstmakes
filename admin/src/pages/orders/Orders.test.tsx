import { screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { Channel, Customer, LithophaneUnit, Order, OrderDetail, Product } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp, SUPPORT } from '../../test/render'

const WHATSAPP: Channel = { id: 1, code: 'whatsapp', kind: 'whatsapp', commission_pct: '0.00', active: true }
const AMAZON: Channel = { id: 2, code: 'amazon', kind: 'marketplace', commission_pct: '15.00', active: true }
const DINO: Product = { id: 10, sku: 'DSK-001', name: 'Desk dino', category: 'decor', tracking_level: 'batch', base_price: '149.00', reorder_level: 12, active: true }
const LITHO: Product = { ...DINO, id: 11, sku: 'LTH-A5', name: 'Lithophane A5', category: 'lithophane', tracking_level: 'unit' }
const ANU: Customer = { id: 5, name: 'Anu', phone: '9800000000', email: '', address_json: {}, source_channel: null, active: true }

const ORDER: Order = {
  id: 7, order_no: 'MST-10003', channel: 1, channel_code: 'whatsapp', channel_order_ref: 'MST-10003', customer: 5,
  customer_name: 'Anu', status: 'new', subtotal: '899.00', shipping_fee: '60.00', gst_amount: '107.88', total: '1066.88',
  payment_status: 'pending', placed_at: '2026-11-30T05:00:00Z', created_at: '2026-11-30T05:00:00Z', updated_at: '2026-11-30T05:00:00Z',
}
const DETAIL: OrderDetail = {
  ...ORDER,
  items: [{ id: 70, product: 11, sku: 'LTH-A5', name: 'Lithophane A5', from_stock: false, qty: 1, unit_price: '899.00', gst_rate: '12.00', unit_cost: null }],
  shipments: [],
}
const UNIT: LithophaneUnit = { id: 21, unit_code: 'LP-0001', order: 7, order_no: 'MST-10003', product: 11, status: 'awaiting_photo', size: '', approved_at: null, batch: null }

const posts = (calls: Call[]) => calls.filter((c) => c.method === 'POST')

describe('orders', () => {
  it('opens the panel for Support on the orders, without the production screens', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /orders/': { body: page([ORDER]) } })
    renderApp('/', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'Orders' })).toBeInTheDocument()
    expect(await screen.findByRole('link', { name: 'MST-10003' })).toHaveAttribute('href', '/orders/7')
    const menu = screen.getByRole('navigation', { name: 'Main' })
    expect(within(menu).getByRole('link', { name: 'Orders' })).toBeInTheDocument()
    expect(within(menu).queryByRole('link', { name: 'Batches' })).not.toBeInTheDocument()
    expect(within(menu).queryByRole('link', { name: 'Dashboard' })).not.toBeInTheDocument()
  })

  it('shows Production no orders', async () => {
    mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /dashboard/': { body: {} }, 'GET /products/': { body: page([]) }, 'GET /printers/': { body: page([]) }, 'GET /runs/': { body: page([]) } })
    renderApp('/orders', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).queryByRole('link', { name: 'Orders' })).not.toBeInTheDocument()
  })

  it('sends the status filter and the search to the list', async () => {
    const { calls } = mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /orders/': { body: page([ORDER]) } })
    const { user } = renderApp('/orders', { token: 't' })
    await user.click(await screen.findByRole('link', { name: 'Confirmed' }))
    await user.type(screen.getByRole('searchbox', { name: 'Search orders' }), 'Anu')
    await user.click(screen.getByRole('button', { name: 'Search' }))
    await screen.findByRole('link', { name: 'MST-10003' })
    const last = calls.filter((c) => c.path === '/orders/').at(-1)!
    expect([last.query.get('status'), last.query.get('search')]).toEqual(['confirmed', 'Anu'])
  })

  it('enters a WhatsApp order for a new customer', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /channels/': { body: page([WHATSAPP, AMAZON, { ...AMAZON, id: 3, code: 'old', active: false }]) },
      'GET /products/': { body: page([DINO, LITHO]) },
      'POST /customers/': { status: 201, body: ANU },
      'POST /orders/': { status: 201, body: DETAIL },
      'GET /orders/7/': { body: DETAIL },
    })
    const { user } = renderApp('/orders/new', { token: 't' })
    const form = await screen.findByRole('form', { name: 'New order' })
    expect(within(form).queryByRole('option', { name: 'old' })).not.toBeInTheDocument()
    await user.selectOptions(within(form).getByLabelText('Channel'), 'whatsapp')
    expect(within(form).getByLabelText('Reference (optional)')).toBeInTheDocument()
    await user.click(within(form).getByRole('button', { name: 'New customer' }))
    const added = within(form).getByRole('group', { name: 'New customer' })
    await user.type(within(added).getByLabelText('Name'), 'Anu')
    await user.type(within(added).getByLabelText('Phone'), '9800000000')
    await user.type(within(added).getByLabelText('City'), 'Kochi')
    await user.click(within(added).getByRole('button', { name: 'Add customer' }))
    expect(await within(form).findByText('Anu')).toBeInTheDocument()
    const item = within(form).getByRole('group', { name: 'Item 1' })
    await user.selectOptions(within(item).getByLabelText('Product'), 'LTH-A5 · Lithophane A5 (made to order)')
    await user.type(within(item).getByLabelText(/Unit price/), '899')
    await user.clear(within(form).getByLabelText('Shipping fee (₹)'))
    await user.type(within(form).getByLabelText('Shipping fee (₹)'), '60')
    await user.click(within(form).getByRole('button', { name: 'Save order' }))
    expect(await screen.findByRole('heading', { name: 'MST-10003' })).toBeInTheDocument()
    expect(posts(calls).map((c) => c.body)).toEqual([
      { name: 'Anu', phone: '9800000000', email: '', address_json: { city: 'Kochi' }, source_channel: 1 },
      { channel: 1, channel_order_ref: '', customer: 5, items: [{ product: 11, qty: 1, unit_price: '899' }], shipping_fee: '60', payment_status: 'pending' },
    ])
  })

  it('asks a marketplace order for its id and shows the errors where they belong', async () => {
    mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /channels/': { body: page([AMAZON]) },
      'GET /products/': { body: page([DINO]) },
      'GET /customers/': { body: page([ANU]) },
      'POST /orders/': () => apiError(400, 'validation_error', 'Invalid input', { items: [{ qty: ['Ensure this value is less than or equal to 10000.'] }] }),
    })
    const { user } = renderApp('/orders/new', { token: 't' })
    const form = await screen.findByRole('form', { name: 'New order' })
    await user.selectOptions(within(form).getByLabelText('Channel'), 'amazon')
    await user.type(within(form).getByRole('searchbox', { name: 'Find a customer' }), 'Anu')
    await user.click(within(form).getByRole('button', { name: 'Find' }))
    await user.click(await within(form).findByRole('button', { name: 'Anu' }))
    await user.selectOptions(within(form).getByLabelText('Product'), 'DSK-001 · Desk dino')
    const save = within(form).getByRole('button', { name: 'Save order' })
    expect(save).toBeDisabled() // the marketplace order id is missing
    await user.type(within(form).getByLabelText('Marketplace order id'), '402-1')
    await user.clear(within(form).getByLabelText('Qty'))
    await user.type(within(form).getByLabelText('Qty'), '20000')
    await user.click(save)
    expect(await within(form).findByText('Ensure this value is less than or equal to 10000.')).toBeInTheDocument()
  })

  it('shows a duplicate order in the banner, not as a field message', async () => {
    mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /channels/': { body: page([AMAZON]) },
      'GET /products/': { body: page([DINO]) },
      'GET /customers/': { body: page([ANU]) },
      'POST /orders/': () => apiError(409, 'duplicate_order', 'Order 402-1 from amazon is already recorded', { channel_order_ref: '402-1' }),
    })
    const { user } = renderApp('/orders/new', { token: 't' })
    const form = await screen.findByRole('form', { name: 'New order' })
    await user.selectOptions(within(form).getByLabelText('Channel'), 'amazon')
    await user.type(within(form).getByLabelText('Marketplace order id'), '402-1')
    await user.type(within(form).getByRole('searchbox', { name: 'Find a customer' }), 'Anu{Enter}')
    await user.click(await within(form).findByRole('button', { name: 'Anu' }))
    await user.selectOptions(within(form).getByLabelText('Product'), 'DSK-001 · Desk dino')
    await user.click(within(form).getByRole('button', { name: 'Save order' }))
    expect(await within(form).findByRole('alert')).toHaveTextContent('Order 402-1 from amazon is already recorded')
    expect(within(form).getAllByRole('alert')).toHaveLength(1)
  })

  it('confirms with an Idempotency-Key, shows the stock shortfall, and keeps the key for the retry', async () => {
    let short = true
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': { body: { ...DETAIL, items: [{ ...DETAIL.items[0], product: 10, sku: 'DSK-001', qty: 3 }] } },
      'POST /orders/7/confirm/': () =>
        short
          ? apiError(409, 'insufficient_stock', 'Not enough stock for 1 item(s), 2 unit(s) short', {
              items: [{ order_item_id: 70, product_id: 10, sku: 'DSK-001', requested: 3, available: 1, shortfall: 2 }],
            })
          : { body: { ...DETAIL, status: 'confirmed' } },
      'GET /lithophane/': { body: page([UNIT]) },
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Confirm order' }))
    const table = await screen.findByRole('table', { name: 'Stock short' })
    expect(within(table).getByText('DSK-001').closest('tr')).toHaveTextContent('DSK-001312')
    short = false
    await user.click(screen.getByRole('button', { name: 'Confirm order' }))
    expect(await screen.findByText('confirmed')).toBeInTheDocument()
    const keys = posts(calls).map((c) => c.headers['Idempotency-Key'])
    expect(keys).toHaveLength(2)
    expect(keys[0]).toMatch(/^[\w-]{16,}$/)
    expect(keys[1]).toBe(keys[0])
    // a confirmed lithophane order lists its units
    expect(await screen.findByText('LP-0001')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/lithophane/')!.query.get('order')).toBe('7')
    expect(screen.queryByRole('button', { name: 'Confirm order' })).not.toBeInTheDocument()
  })

  it('reloads the order when someone else moved it meanwhile', async () => {
    let reads = 0
    mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': () => {
        reads += 1
        return { body: reads === 1 ? DETAIL : { ...DETAIL, status: 'confirmed' } }
      },
      'POST /orders/7/confirm/': () => apiError(409, 'wrong_status', 'Order is confirmed; this needs new', { status: 'confirmed' }),
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Confirm order' }))
    expect(await screen.findByText('Order is confirmed; this needs new')).toBeInTheDocument()
    expect(await screen.findByText('confirmed')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Confirm order' })).not.toBeInTheDocument()
  })

  it('says when more customers match, and that a lost answer may have saved the order', async () => {
    mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /channels/': { body: page([WHATSAPP]) },
      'GET /products/': { body: page([DINO]) },
      'GET /customers/': { body: { ...page([ANU]), count: 30, next: 'http://localhost/api/v1/customers/?page=2&search=Anu' } },
    })
    const { user } = renderApp('/orders/new', { token: 't' })
    const form = await screen.findByRole('form', { name: 'New order' })
    await user.selectOptions(within(form).getByLabelText('Channel'), 'whatsapp')
    await user.type(within(form).getByRole('searchbox', { name: 'Find a customer' }), 'Anu{Enter}')
    expect(await within(form).findByText(/More customers match/)).toBeInTheDocument()
    await user.click(within(form).getByRole('button', { name: 'Anu' }))
    await user.selectOptions(within(form).getByLabelText('Product'), 'DSK-001 · Desk dino')
    vi.mocked(fetch).mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await user.click(within(form).getByRole('button', { name: 'Save order' }))
    expect(await within(form).findByRole('alert')).toHaveTextContent('check the Orders list before saving it again')
  })

  it('asks before cancelling', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': { body: { ...DETAIL, customer_has_account: true,
        items: [{ ...DETAIL.items[0], name: 'Lithophane A5', from_stock: false },
          { ...DETAIL.items[0], id: 71, product: 10, sku: 'DSK-001', name: 'Desk dino', from_stock: true }] } },
      'POST /orders/7/cancel/': { body: { ...DETAIL, status: 'cancelled' } },
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    expect(await screen.findByText(/Store account/)).toBeInTheDocument()  // ordered from a store account (#337)
    expect(screen.getByRole('table', { name: 'Items' })).toHaveTextContent('Made to order')  // packing reads it (#341)
    expect(screen.getByRole('table', { name: 'Items' })).toHaveTextContent('Lithophane A5')
    expect(screen.getByRole('table', { name: 'Items' })).toHaveTextContent('From stock')
    await user.click(await screen.findByRole('button', { name: 'Cancel order' }))
    await user.click(within(screen.getByRole('group', { name: 'Confirm cancel' })).getByRole('button', { name: 'Keep it' }))
    expect(posts(calls)).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Cancel order' }))
    await user.click(screen.getByRole('button', { name: 'Yes, cancel the order' }))
    expect(await screen.findByText('cancelled')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Actions' })).not.toBeInTheDocument()
    expect(posts(calls).map((c) => c.path)).toEqual(['/orders/7/cancel/'])
  })

  it('hides the actions from a role that may only look at orders', async () => {
    const packing = { id: 4, username: 'packer', role: 'Packing', permissions: ['catalog.view_product', 'sales.view_salesorder', 'sales.ship_salesorder'] }
    mockApi({ 'GET /me/': { body: packing }, 'GET /orders/': { body: page([ORDER]) }, 'GET /orders/7/': { body: DETAIL } })
    const { user } = renderApp('/orders', { token: 't' })
    expect(screen.queryByRole('link', { name: 'New order' })).not.toBeInTheDocument()
    await user.click(await screen.findByRole('link', { name: 'MST-10003' }))
    expect(await screen.findByRole('heading', { name: 'MST-10003' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Actions' })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Lithophane units' })).not.toBeInTheDocument()
  })

  it('shows the online payment of a website order', async () => {
    mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': { body: { ...DETAIL, payment_status: 'paid', payment_ref: 'order_RZP1', payment_id: 'pay_1',
        paid_at: '2026-12-02T05:00:00Z' } },
      'GET /lithophane/': { body: page([]) },
    })
    renderApp('/orders/7', { token: 't' })
    expect(await screen.findByText('order_RZP1')).toBeInTheDocument()
    expect(screen.getByText('pay_1')).toBeInTheDocument()
    expect(screen.getByText('Paid', { selector: 'dt' })).toBeInTheDocument()
  })

  it('shows each made-to-order line print, and the Owner its breakdown with an own price', async () => {
    const print = { kind: 'honeycomb' as const, size: 'Large', style: 'duo' as const, grams: '180.00', minutes: 605, panels: 2,
      profiles: [{ kind: 'process', profile: 3, name: 'Honeycomb 0.20 mm', number: 2 }],
      price_steps: { filament: '162.00', frame_print: '58.60', full_unit_cost: '220.60', store_gst: '0.00',
        suggested_price: '2799.00' }, sold_at: '2999.00' }
    const order = { ...DETAIL, items: [{ ...DETAIL.items[0], sku: 'HONEYCOMB', print },
      { ...DETAIL.items[0], id: 71, sku: 'DSK-001', print: null }] }
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /orders/7/': { body: order }, 'GET /lithophane/': { body: page([]) } })
    renderApp('/orders/7', { token: 't' })
    const details = await screen.findByRole('region', { name: 'Print details' })
    const line = within(details).getByRole('article', { name: 'Print of HONEYCOMB' })
    expect(line).toHaveTextContent('Honeycomb, Black & white · Large · 2 panels')
    expect(line).toHaveTextContent('180 g')
    expect(line).toHaveTextContent('10 h 5 min')
    expect(line).toHaveTextContent('Honeycomb 0.20 mm v2')
    const breakdown = within(line).getByRole('table', { name: 'Price breakdown, as priced' })
    expect(within(breakdown).getByRole('row', { name: /Frame print/ })).toHaveTextContent('₹58.60')
    expect(within(breakdown).getByRole('row', { name: /^Price/ })).toHaveTextContent('₹2,799.00')
    expect(within(breakdown).getByRole('row', { name: /Sold at/ })).toHaveTextContent('₹2,999.00')
    expect(within(breakdown).getByRole('row', { name: /Unit cost \(the lines above\)/ })).toHaveClass('subtotal')
    expect(within(breakdown).getByRole('row', { name: /Store GST/ })).toBeInTheDocument()
    expect(within(details).queryByRole('article', { name: 'Print of DSK-001' })).not.toBeInTheDocument()
  })

  it('lists the honeycomb pieces and lithophane units of a confirmed order with their batches', async () => {
    const piece = {
      id: 31, unit_code: 'HC-0001', status: 'built' as const, legacy_number: null, product: 12,
      order: { id: 7, order_no: 'MST-10003', status: 'confirmed' },
      batch: { id: 9, batch_no: 'MSM-20261210-01', status: 'planned' as const },
      frame: { name: 'Large', shape: 'rect', orient: 'portrait', outer_mm: null },
      thumb_url: null, photo_deleted_at: null, created_at: '2026-12-04T10:00:00Z',
    }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /orders/7/': { body: { ...DETAIL, status: 'confirmed' } },
      'GET /lithophane/': { body: page([UNIT]) },
      'GET /honeycomb/units/': { body: page([piece]) },
    })
    renderApp('/orders/7', { token: 't' })
    const pieces = await screen.findByRole('table', { name: 'Honeycomb pieces' })
    expect(within(pieces).getByRole('link', { name: 'HC-0001' })).toHaveAttribute('href', '/honeycomb/31')
    expect(within(pieces).getByRole('link', { name: 'MSM-20261210-01' })).toHaveAttribute('href', '/batches/9')
    const units = screen.getByRole('table', { name: 'Lithophane units' })
    expect(within(units).getByText('Not in a batch')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/honeycomb/units/')!.query.get('order')).toBe('7')
  })

  it('maps waiting units onto planned batches, takes one out, and links New batch with them ticked', async () => {
    const ready = { ...UNIT, id: 22, unit_code: 'LP-0002', status: 'approved' as const }
    const plate = {
      id: 9, batch_no: 'MSM-20261210-01', product: 11, qty_planned: 1, qty_good: 0, qty_rejected: 0,
      status: 'planned' as const, started_at: null, ended_at: null, lithophane_units: ['LP-0003'], runs: [],
    }
    const onPlate = { ...UNIT, id: 23, unit_code: 'LP-0003', status: 'approved' as const, batch: 9,
      batch_no: 'MSM-20261210-01', batch_status: 'planned' as const }
    const other = { ...plate, id: 10, batch_no: 'MSM-OTHER', product: 99 }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /orders/7/': { body: { ...DETAIL, status: 'confirmed' } },
      'GET /lithophane/': { body: page([ready, onPlate]) },
      'GET /honeycomb/units/': { body: page([]) },
      'GET /batches/': { body: page([plate, other]) },
      'POST /batches/9/units/': { body: plate },
      'DELETE /batches/9/units/23/': { body: plate },
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    const add = await screen.findByRole('combobox', { name: 'Add LP-0002 to a batch' })
    expect(await within(add).findByRole('option', { name: 'MSM-20261210-01 (1 planned)' })).toBeInTheDocument()
    expect(within(add).queryByRole('option', { name: /MSM-OTHER/ })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Plan a batch for 1 waiting' })).toHaveAttribute(
      'href', '/batches/new?product=11&units=22',
    )
    await user.selectOptions(add, '9')
    await user.click(screen.getByRole('button', { name: 'Take LP-0003 out of MSM-20261210-01' }))
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ units: [22] })
    expect(calls.some((c) => c.method === 'DELETE' && c.path === '/batches/9/units/23/')).toBe(true)
    expect(calls.find((c) => c.path === '/batches/')!.query.get('status')).toBe('planned')
  })

  it('offers no batch actions without the plan permission', async () => {
    mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': { body: { ...DETAIL, status: 'confirmed' } },
      'GET /lithophane/': { body: page([{ ...UNIT, status: 'approved' }]) },
    })
    renderApp('/orders/7', { token: 't' })
    expect(await screen.findByText('LP-0001')).toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: /to a batch/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Plan a batch/ })).not.toBeInTheDocument()
  })

  it('shows the print without money to a role without costs', async () => {
    const print = { kind: 'lithophane' as const, size: '15 x 20 cm', style: null, grams: '42.50', minutes: 45, panels: 1,
      profiles: [] }
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /orders/7/': { body: { ...DETAIL, items: [{ ...DETAIL.items[0], print }] } },
      'GET /lithophane/': { body: page([]) } })
    renderApp('/orders/7', { token: 't' })
    const line = await screen.findByRole('article', { name: 'Print of LTH-A5' })
    expect(line).toHaveTextContent('Lithophane · 15 x 20 cm')
    expect(line).toHaveTextContent('45 min')
    expect(within(line).queryByRole('table')).not.toBeInTheDocument()
  })

  it('shows no payment rows for an order paid outside the website', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /orders/7/': { body: { ...DETAIL, payment_ref: '', paid_at: null } },
      'GET /lithophane/': { body: page([]) } })
    renderApp('/orders/7', { token: 't' })
    await screen.findByRole('heading', { name: 'MST-10003' })
    expect(screen.queryByText('Payment reference')).not.toBeInTheDocument()
  })

  it('records a payment taken outside the app and shows the confirmed order', async () => {
    const offline = { ...DETAIL, channel_code: 'website', payment_mode: 'offline' as const, payment_ref: '' }
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': { body: offline },
      'POST /orders/7/record-payment/': { body: { ...offline, status: 'in_production', payment_status: 'paid',
        payment_method: 'upi', payment_id: 'manual:4123987', paid_at: '2026-12-03T05:00:00Z', payment_result: 'confirmed' } },
      'GET /lithophane/': { body: page([UNIT]) },
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Record payment' })
    expect(screen.getByText(/to be paid on WhatsApp or Instagram/)).toBeInTheDocument()
    // a reference is needed except for cash
    await user.click(within(panel).getByRole('button', { name: /Record .* paid/ }))
    expect(await within(panel).findByText('Enter the UPI or bank reference.')).toBeInTheDocument()
    expect(posts(calls)).toHaveLength(0)
    await user.type(within(panel).getByLabelText('Reference'), ' 4123987 ')
    await user.click(within(panel).getByRole('button', { name: /Record .* paid/ }))
    expect(await screen.findByText('4123987')).toBeInTheDocument()
    const call = posts(calls)[0]
    expect(call.path).toBe('/orders/7/record-payment/')
    expect(call.body).toEqual({ method: 'upi', reference: '4123987' }) // today: the server uses now
    expect(call.headers['Idempotency-Key']).toMatch(/^[\w-]{16,}$/)
    expect(screen.getByText(/Paid · UPI/)).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Record payment' })).not.toBeInTheDocument()
  })

  it('cash needs no reference, an earlier date is sent, and a failed confirm is shown', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': { body: DETAIL },
      'POST /orders/7/record-payment/': { body: { ...DETAIL, payment_status: 'paid', payment_method: 'cash',
        payment_id: 'manual:cash', payment_result: 'paid_not_confirmed' } },
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Record payment' })
    await user.selectOptions(within(panel).getByLabelText('Paid by'), 'cash')
    const date = within(panel).getByLabelText('Date paid')
    await user.clear(date)
    await user.type(date, '2026-12-01')
    await user.click(within(panel).getByRole('button', { name: /Record .* paid/ }))
    expect(await screen.findByText(/could not be confirmed/)).toBeInTheDocument()
    expect(posts(calls)[0].body).toEqual({ method: 'cash', reference: '', paid_at: '2026-12-01T12:00:00+05:30' })
  })

  it('puts the server refusals under their fields', async () => {
    mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': { body: DETAIL },
      'POST /orders/7/record-payment/': apiError(400, 'validation_error', 'The payment details are not valid', {
        paid_at: ['The payment date is long before the order was placed; check the year.'] }),
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Record payment' })
    await user.type(within(panel).getByLabelText('Reference'), 'r1')
    await user.click(within(panel).getByRole('button', { name: /Record .* paid/ }))
    expect(await within(panel).findByText(/check the year/)).toBeInTheDocument()
  })

  it('offers no recording for a Razorpay order, a paid one, or without the permission', async () => {
    for (const [user, detail] of [
      [SUPPORT, { ...DETAIL, payment_ref: 'order_RZP1' }],
      [SUPPORT, { ...DETAIL, payment_status: 'paid' as const }],
      [{ ...SUPPORT, permissions: SUPPORT.permissions.filter((p) => p !== 'sales.record_payment_salesorder') }, DETAIL],
      // may record but not confirm: a new order cannot be recorded (the server refuses it too)
      [{ ...SUPPORT, permissions: SUPPORT.permissions.filter((p) => p !== 'sales.confirm_salesorder') }, DETAIL],
    ] as const) {
      mockApi({ 'GET /me/': { body: user }, 'GET /orders/7/': { body: detail }, 'GET /lithophane/': { body: page([]) } })
      const { unmount } = renderApp('/orders/7', { token: 't' })
      await screen.findByRole('heading', { name: 'MST-10003' })
      expect(screen.queryByRole('region', { name: 'Record payment' })).not.toBeInTheDocument()
      unmount()
    }
  })

  it('lists unpaid offline orders as Pay offline', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /orders/': { body: page([
      { ...ORDER, payment_mode: 'offline' }, { ...ORDER, id: 8, order_no: 'MST-10004', payment_status: 'paid' },
    ]) } })
    renderApp('/orders', { token: 't' })
    expect((await screen.findByText('MST-10003')).closest('tr')).toHaveTextContent('Pay offline')
    expect(screen.getByText('MST-10004').closest('tr')).toHaveTextContent('Paid')
  })

  it('a payment day before the order time is sent as the order time', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': { body: { ...DETAIL, placed_at: '2026-11-30T12:30:00Z' } }, // 18:00 IST
      'POST /orders/7/record-payment/': { body: { ...DETAIL, payment_status: 'paid' } },
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Record payment' })
    await user.type(within(panel).getByLabelText('Reference'), 'r1')
    const date = within(panel).getByLabelText('Date paid')
    await user.clear(date)
    await user.type(date, '2026-11-30')
    await user.click(within(panel).getByRole('button', { name: /Record .* paid/ }))
    await vi.waitFor(() => expect(posts(calls)).toHaveLength(1))
    expect(posts(calls)[0].body).toEqual({ method: 'upi', reference: 'r1', paid_at: '2026-11-30T12:30:00Z' })
  })

  it('reloads the order when it was paid meanwhile, and a changed form gets a new key', async () => {
    let reads = 0
    let answer = apiError(409, 'idempotency_key_reused', 'This Idempotency-Key was already used for a different request')
    const { calls } = mockApi({
      'GET /me/': { body: SUPPORT },
      'GET /orders/7/': () => {
        reads += 1
        return { body: reads < 3 ? DETAIL : { ...DETAIL, payment_status: 'paid', payment_method: 'upi' } }
      },
      'POST /orders/7/record-payment/': () => answer,
      'GET /lithophane/': { body: page([]) },
    })
    const { user } = renderApp('/orders/7', { token: 't' })
    let panel = await screen.findByRole('region', { name: 'Record payment' })
    await user.type(within(panel).getByLabelText('Reference'), '412398')
    vi.mocked(fetch).mockRejectedValueOnce(new TypeError('Failed to fetch')) // the answer is lost
    await user.click(within(panel).getByRole('button', { name: /Record .* paid/ }))
    expect(await within(panel).findByRole('alert')).toBeInTheDocument()
    await user.type(within(panel).getByLabelText('Reference'), '7') // a typo fixed: a new request
    await user.click(within(panel).getByRole('button', { name: /Record .* paid/ }))
    await vi.waitFor(() => expect(reads).toBe(2)) // idempotency_key_reused: the order is read again
    const keys = posts(calls).map((c) => c.headers['Idempotency-Key'])
    expect(keys).toHaveLength(1) // the lost attempt never reached the mock; the second used a fresh key
    panel = await screen.findByRole('region', { name: 'Record payment' })
    answer = apiError(409, 'not_pending', 'This order is already paid', { payment_status: 'paid' })
    await user.click(within(panel).getByRole('button', { name: /Record .* paid/ }))
    await vi.waitFor(() => expect(screen.queryByRole('region', { name: 'Record payment' })).not.toBeInTheDocument())
    expect(screen.getByText(/Paid · UPI/)).toBeInTheDocument()
  })
})
