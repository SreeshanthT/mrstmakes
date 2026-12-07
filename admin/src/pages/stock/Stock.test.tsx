import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { StockLot, Movement, PartLot, StockRow } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, SUPPORT, renderApp } from '../../test/render'

const DINO: StockRow = {
  product: 7, sku: 'DINO-01', name: 'Dino', tracking_level: 'batch', on_hand: 9, reserved: 4, available: 5,
  reorder_level: 10, lots: 2, low: true, value: '90.00',
}
const CAT: StockRow = { ...DINO, product: 8, sku: 'CAT-01', name: 'Cat', available: 20, on_hand: 20, reserved: 0, low: false, value: '200.00' }
const LITHO: StockRow = { ...DINO, product: 9, sku: 'LIT', name: 'Lithophane', tracking_level: 'unit', low: false, value: '50.00' }
const LOT: StockLot = {
  id: 4, product: 7, sku: 'DINO-01', product_name: 'Dino', batch: 3, batch_no: 'B-0003', on_hand: 7, reserved: 2,
  available: 5, location: 'Shelf A', unit_cost: '10.00', created_at: '2026-12-01T10:00:00Z',
}
const MOVES: Movement[] = [
  { id: 1, lot: 4, movement_type: 'batch_in', qty: 9, order_item: null, order_id: null, order_no: null, reason: '', actor: 1, actor_name: 'owner', occurred_at: '2026-12-01T10:00:00Z' },
  { id: 2, lot: 4, movement_type: 'reserve', qty: 2, order_item: 5, order_id: 11, order_no: 'MST-10011', reason: '', actor: 1, actor_name: 'owner', occurred_at: '2026-12-02T10:00:00Z' },
  { id: 3, lot: 4, movement_type: 'adjust', qty: -2, order_item: null, order_id: null, order_no: null, reason: 'broken', actor: 1, actor_name: 'owner', occurred_at: '2026-12-03T10:00:00Z' },
]
const LEG: PartLot = {
  id: 21, part: 2, part_name: 'Leg', product: 7, sku: 'DINO-01', batch: 3, batch_no: 'B-0003', on_hand: 4,
  unit_cost: '2.50', created_at: '2026-12-01T10:00:00Z',
}

describe('stock page', () => {
  it('lists the stocked products with the low ones marked and the value for the Owner', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /stock/': { body: [CAT, DINO, LITHO] } })
    const { user } = renderApp('/stock', { token: 't' })
    const dino = (await screen.findByRole('link', { name: 'DINO-01' })).closest('tr')!
    expect(dino).toHaveClass('row-low')
    expect(within(dino).getByText('Low')).toBeInTheDocument()
    expect(within(dino).getByText('₹90.00')).toBeInTheDocument()
    expect(screen.queryByText('LIT')).not.toBeInTheDocument() // made to order: never in stock
    expect(screen.getByText('₹290.00')).toBeInTheDocument()

    await user.click(screen.getByLabelText(/Low stock only/))
    expect(screen.queryByText('CAT-01')).not.toBeInTheDocument()
    await user.click(screen.getByLabelText(/Low stock only/))
    await user.type(screen.getByLabelText('Search'), 'cat')
    expect(screen.queryByText('DINO-01')).not.toBeInTheDocument()
    expect(screen.getByText('CAT-01')).toBeInTheDocument()
  })

  it('hides the value without view_costs and shows Support no parts tab', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /stock/': { body: [DINO] } })
    renderApp('/stock', { token: 't' })
    await screen.findByText('DINO-01')
    expect(screen.queryByText('Value')).not.toBeInTheDocument()
    expect(screen.queryByRole('navigation', { name: 'Stock' })).not.toBeInTheDocument()
  })

  it('scraps and adjusts leftover parts on the parts tab', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /part-stock/': { body: page([LEG]) },
      'POST /part-stock/21/adjust/': { body: { ...LEG, on_hand: 3 } },
    })
    const { user } = renderApp('/stock?tab=parts', { token: 't' })
    const row = (await screen.findByText('Leg')).closest('tr')!
    expect(within(row).getByText('₹2.50')).toBeInTheDocument()
    await user.click(within(row).getByRole('button', { name: /Adjust/ }))
    const form = screen.getByRole('group', { name: 'Adjust Leg lot 21' })
    const send = within(form).getByRole('button', { name: 'Adjust count' })
    expect(send).toBeDisabled()
    await user.type(within(form).getByLabelText(/Change/), '-1')
    await user.type(within(form).getByLabelText('Why'), 'counted')
    await user.click(send)
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ qty: -1, reason: 'counted' })
    expect(calls.find((c) => c.path === '/part-stock/')?.query.get('in_stock')).toBe('true')
  })

  it('gives Production the parts tab but no part actions', async () => {
    mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /stock/': { body: [DINO] }, 'GET /part-stock/': { body: page([LEG]) } })
    const { user } = renderApp('/stock', { token: 't' })
    await screen.findByText('DINO-01')
    await user.click(screen.getByRole('link', { name: 'Parts' }))
    const row = (await screen.findByText('Leg')).closest('tr')!
    expect(within(row).queryByRole('button')).not.toBeInTheDocument()
    expect(screen.queryByText('Cost each')).not.toBeInTheDocument()
  })
})

describe('product stock page', () => {
  it('shows a lot ledger with the running balance and adjusts it', async () => {
    let lot = LOT
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /lots/': () => ({ body: page([lot]) }),
      'GET /products/7/': { body: { id: 7, sku: 'DINO-01', name: 'Dino' } },
      'GET /lots/4/movements/': { body: MOVES },
      'POST /lots/4/adjust/': (call) => {
        lot = { ...lot, on_hand: 8, available: 6 }
        return { body: { ...lot, ...(call.body as object) } }
      },
    })
    const { user } = renderApp('/stock/7', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'DINO-01 Dino' })).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/lots/')?.query.get('product')).toBe('7')
    await user.click(screen.getByRole('button', { name: /Show ledger of lot 4/ }))
    const ledger = await screen.findByRole('table', { name: 'Ledger of lot 4' })
    const rows = within(ledger).getAllByRole('row').slice(1)
    expect(rows.map((r) => within(r).getAllByRole('cell')[4].textContent)).toEqual(['9', '9', '7'])
    expect(within(ledger).getByRole('link', { name: 'MST-10011' })).toHaveAttribute('href', '/orders/11')
    expect(within(ledger).getByText('broken')).toBeInTheDocument()
    expect(rows.map((r) => within(r).getAllByRole('cell')[3].textContent)).toEqual(['+9', '—', '−2'])

    await user.click(screen.getByRole('button', { name: 'Adjust count' }))
    const form = screen.getByRole('group', { name: 'Adjust lot 4' })
    await user.type(within(form).getByLabelText(/Change/), '+1')
    await user.type(within(form).getByLabelText('Why'), 'found one')
    await user.click(within(form).getByRole('button', { name: 'Adjust count' }))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ qty: 1, reason: 'found one' })
    expect(await screen.findByRole('cell', { name: '8' })).toBeInTheDocument()
  })

  it('shows a refused adjust and offers no adjust without the permission', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /lots/': { body: page([LOT]) },
      'GET /lots/4/movements/': { body: MOVES },
      'POST /lots/4/adjust/': apiError(409, 'below_reserved', '2 units are reserved; on hand cannot go below that'),
    })
    const { user } = renderApp('/stock/7?lot=4', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Adjust count' }))
    const form = screen.getByRole('group', { name: 'Adjust lot 4' })
    await user.type(within(form).getByLabelText(/Change/), '-7')
    await user.type(within(form).getByLabelText('Why'), 'counted')
    await user.click(within(form).getByRole('button', { name: 'Adjust count' }))
    expect(await screen.findByText(/cannot go below that/)).toBeInTheDocument()
  })

  it('lets Support read the ledger but not adjust', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /lots/': { body: page([LOT]) }, 'GET /lots/4/movements/': { body: MOVES } })
    renderApp('/stock/7?lot=4', { token: 't' })
    await screen.findByRole('table', { name: 'Ledger of lot 4' })
    expect(screen.queryByRole('button', { name: 'Adjust count' })).not.toBeInTheDocument()
    expect(screen.queryByText('Cost each')).not.toBeInTheDocument()
  })
})

describe('stock menu item', () => {
  it('shows Stock with parts stock but no product stock, opening on the Parts tab', async () => {
    // the panel opens for order roles; this one may also read parts stock, not product stock
    const PARTS_ONLY = { id: 5, username: 'parts', role: 'Custom', permissions: ['inventory.view_partstocklot', 'sales.view_salesorder'] }
    mockApi({ 'GET /me/': { body: PARTS_ONLY }, 'GET /part-stock/': { body: page([LEG]) } })
    renderApp('/stock', { token: 't' })
    expect(await screen.findByText('Leg')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /^Stock$/ })).toHaveAttribute('href', '/stock')
  })

  it('shows Stock to Support and hides it without either permission', async () => {
    mockApi({ 'GET /me/': { body: SUPPORT }, 'GET /stock/': { body: [] }, 'GET /orders/': { body: page([]) } })
    renderApp('/stock', { token: 't' })
    expect(await screen.findByRole('link', { name: /^Stock$/ })).toBeInTheDocument()
  })

  it('leaves Stock out of the menu without either permission', async () => {
    const ORDERS_ONLY = { id: 6, username: 'orders', role: 'Custom', permissions: ['sales.view_salesorder'] }
    mockApi({ 'GET /me/': { body: ORDERS_ONLY }, 'GET /orders/': { body: page([]) } })
    renderApp('/orders', { token: 't' })
    expect(await screen.findByRole('link', { name: /^Orders$/ })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /^Stock$/ })).not.toBeInTheDocument()
  })

  it('names the product on a page with no lots yet', async () => {
    mockApi({
      'GET /me/': { body: OWNER }, 'GET /lots/': { body: page([]) },
      'GET /products/7/': { body: { id: 7, sku: 'DINO-01', name: 'Dino' } },
    })
    renderApp('/stock/7', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'DINO-01 Dino' })).toBeInTheDocument()
    expect(screen.getByText('This product has no stock lots yet.')).toBeInTheDocument()
  })
})
