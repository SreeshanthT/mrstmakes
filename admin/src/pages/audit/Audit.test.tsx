import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { AuditEntry, OrderDetail } from '../../api/types'
import { mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, SUPPORT, renderApp } from '../../test/render'

const ADJUST: AuditEntry = {
  id: 3, occurred_at: '2026-12-03T05:00:00Z', actor: 'owner', action: 'adjust_stock', table: 'inventory_stocklot', row: '4',
  before: { on_hand: 9 }, after: { on_hand: 7, reason: 'broken' },
}
const JOB: AuditEntry = {
  id: 2, occurred_at: '2026-12-02T05:00:00Z', actor: null, action: 'update', table: 'production_printrun', row: '8',
  before: {}, after: { status: 'finished', lines: [{ part: 'Head', good: 4, rejected: 0 }, { part: 'Body', good: 4, rejected: 1 }, { part: 'Leg', good: 16, rejected: 0 }] },
}

describe('audit log', () => {
  it('opens with the filters from the link and shows each change before and after', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /audit/tables/': { body: ['inventory_stocklot', 'production_printrun'] },
      'GET /audit/': { body: page([ADJUST, JOB]) },
    })
    const { user } = renderApp('/audit?table=inventory_stocklot&row=4', { token: 't' })
    const row = (await screen.findByText('#4')).closest('tr')!
    const sent = calls.find((c) => c.path === '/audit/')!
    expect([sent.query.get('table'), sent.query.get('row')]).toEqual(['inventory_stocklot', '4'])
    expect(within(row).getByText('on_hand').closest('li')).toHaveTextContent('on_hand: 9 → 7')
    expect(within(row).getByText('reason').closest('li')).toHaveTextContent('reason: broken')
    expect(within(row).queryByText(/→ broken/)).not.toBeInTheDocument() // a new key has no before

    const job = screen.getByText('#8').closest('tr')!
    expect(within(job).getByText('system')).toBeInTheDocument()
    const long = within(job).getByText('lines').closest('li')!
    expect(within(long).getByText('Show all')).toBeInTheDocument()
    await user.click(within(long).getByText('Show all'))
    expect(long.querySelector('pre')?.textContent).toContain('"part": "Leg"')

    await user.selectOptions(screen.getByLabelText('Action'), 'adjust_stock')
    await user.type(screen.getByLabelText('From'), '2026-12-01')
    await user.click(screen.getByRole('button', { name: 'Filter' }))
    const last = calls.filter((c) => c.path === '/audit/').at(-1)!
    expect([last.query.get('action'), last.query.get('from'), last.query.get('row')]).toEqual(['adjust_stock', '2026-12-01', '4'])
    await user.click(screen.getByRole('button', { name: 'Clear' }))
    expect([...calls.filter((c) => c.path === '/audit/').at(-1)!.query.keys()]).toEqual([])
  })

  it('keeps the form in step with the URL', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /audit/tables/': { body: ['inventory_stocklot'] }, 'GET /audit/': { body: page([ADJUST]) } })
    const { user } = renderApp('/audit?table=inventory_stocklot&row=4', { token: 't' })
    await screen.findByText('#4')
    expect(screen.getByLabelText('Row id')).toHaveValue('4')
    const nav = screen.getByRole('navigation', { name: 'Main' })
    await user.click(within(nav).getByRole('link', { name: /Audit log/ }))
    expect(screen.getByLabelText('Row id')).toHaveValue('')
    expect(screen.getByLabelText('Table')).toHaveValue('')
  })

  it('shows a cleared value as blank', async () => {
    const cleared: AuditEntry = { ...ADJUST, id: 9, row: '5', action: 'update', table: 'sales_customer', before: { phone: '98' }, after: { phone: '' } }
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /audit/tables/': { body: [] }, 'GET /audit/': { body: page([cleared]) } })
    renderApp('/audit', { token: 't' })
    expect((await screen.findByText('phone')).closest('li')).toHaveTextContent('phone: 98 → (blank)')
  })

  it('is for the Owner only', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /orders/': { body: page([]) } })
    renderApp('/audit', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Audit log/ })).not.toBeInTheDocument()
  })

  it('links a customer and a lot to their history for the Owner only', async () => {
    const customer = { id: 5, name: 'Anu', phone: '', email: '', address_json: {}, source_channel: null, active: true, orders_count: 0 }
    const lot = { id: 4, product: 7, sku: 'DINO-01', product_name: 'Dino', batch: null, batch_no: null, on_hand: 1, reserved: 0,
      available: 1, location: '', created_at: '2026-12-01T05:00:00Z' }
    mockApi({
      'GET /me/': { body: OWNER }, 'GET /customers/5/': { body: customer }, 'GET /orders/': { body: page([]) },
      'GET /lots/': { body: page([lot]) }, 'GET /lots/4/movements/': { body: [] },
    })
    const first = renderApp('/customers/5', { token: 't' })
    expect(await screen.findByRole('link', { name: 'History' })).toHaveAttribute('href', '/audit?table=sales_customer&row=5')
    first.unmount()
    renderApp('/stock/7?lot=4', { token: 't' })
    expect(await screen.findByRole('link', { name: 'Adjustment history' })).toHaveAttribute('href', '/audit?table=inventory_stocklot&row=4')
    expect(screen.getByRole('button', { name: 'Adjust count' })).toBeInTheDocument()
  })

  it('shows Production Adjust on a lot but no history', async () => {
    const lot = { id: 4, product: 7, sku: 'DINO-01', product_name: 'Dino', batch: null, batch_no: null, on_hand: 1, reserved: 0,
      available: 1, location: '', created_at: '2026-12-01T05:00:00Z' }
    const MAKER = { ...PRODUCTION, permissions: [...PRODUCTION.permissions, 'inventory.adjust_stocklot'] }
    mockApi({ 'GET /me/': { body: MAKER }, 'GET /lots/': { body: page([lot]) }, 'GET /lots/4/movements/': { body: [] } })
    renderApp('/stock/7?lot=4', { token: 't' })
    expect(await screen.findByRole('button', { name: 'Adjust count' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Adjustment history' })).not.toBeInTheDocument()
  })

  it('links an order to its history for the Owner', async () => {
    const order: OrderDetail = {
      id: 7, order_no: 'MST-10003', channel: 1, channel_code: 'website', channel_order_ref: 'C1', customer: 5,
      customer_name: 'Anu', status: 'shipped', subtotal: '1.00', shipping_fee: '0.00', gst_amount: '0.00', total: '1.00',
      payment_status: 'paid', placed_at: '2026-11-30T05:00:00Z', created_at: '2026-11-30T05:00:00Z', updated_at: '2026-11-30T05:00:00Z',
      items: [], shipments: [],
    }
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /orders/7/': { body: order }, 'GET /lithophane/': { body: page([]) } })
    renderApp('/orders/7', { token: 't' })
    expect(await screen.findByRole('link', { name: 'History' })).toHaveAttribute('href', '/audit?table=sales_salesorder&row=7')
  })
})
