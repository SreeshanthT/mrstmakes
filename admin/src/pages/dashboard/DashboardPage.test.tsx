import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Dashboard, Printer, Product } from '../../api/types'
import { apiError, mockApi, page, type FakeResponse } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const PRINTERS: Printer[] = [
  { id: 1, code: 'A1-01', name: 'Bambu Lab A1', model: 'A1', serial_no: '', status: 'busy', avg_watts: 100, active: true },
]
const DINO: Product = {
  id: 10, sku: 'DSK-001', name: 'Desk dino', category: 'decor', tracking_level: 'batch', base_price: '149.00',
  reorder_level: 12, active: true,
}

const started = new Date(Date.now() - (2 * 60 + 10) * 60000).toISOString()

const OWNER_DASH: Dashboard = {
  role: 'Owner',
  printing_now: [{ id: 7, batch: 'MSM-20261125-P1-02', printer: 'A1-01', product: 'DSK-001', qty: 10, started_at: started }],
  printers: [{ printer: 'A1-01', status: 'busy' }],
  orders_by_status: { new: 1, confirmed: 0, in_production: 0, ready: 1, shipped: 0, delivered: 0, returned: 0, cancelled: 0 },
  ready_to_pack: 3,
  low_stock: [{ product: 'DSK-001', name: 'Desk dino', available: 7, reorder_level: 12, print_more: 17, unit_cost: '10.18' }],
  low_spools: [{ spool: 2, material: 'PLA', colour: 'black', grams_left: '60.00' }],
  reject_rate: [{ printer: 'A1-01', batches: 1, good: 9, rejected: 1, reject_pct: '10.0' }],
  stock_value: '91.62',
  ledger: { at: '2026-11-25T01:30:00Z', count: 0, mismatch: false },
}

const PRODUCTION_DASH: Dashboard = {
  role: 'Production',
  printing_now: OWNER_DASH.printing_now,
  printers: OWNER_DASH.printers,
  low_stock: [{ product: 'DSK-001', name: 'Desk dino', available: 7, reorder_level: 12, print_more: 17 }],
  low_spools: OWNER_DASH.low_spools,
  reject_rate: OWNER_DASH.reject_rate,
  ledger: null,
}

function routes(me: object, dash: Dashboard | (() => FakeResponse), extra = {}) {
  return {
    'GET /me/': { body: me },
    'GET /dashboard/': typeof dash === 'function' ? dash : { body: dash },
    'GET /printers/': { body: page(PRINTERS) },
    'GET /products/': { body: page([DINO]) },
    'GET /runs/?status=needs_review': { body: page([]) },
    ...extra,
  }
}

describe('dashboard', () => {
  it('shows the Owner every section', async () => {
    mockApi(routes(OWNER, OWNER_DASH))
    renderApp('/', { token: 't' })
    const printing = await screen.findByRole('region', { name: 'Printing now' })
    expect(within(printing).getByRole('link', { name: 'MSM-20261125-P1-02' })).toHaveAttribute('href', '/batches/7')
    expect(within(printing).getByText('2 h 10 min')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Printers' })).getByText('busy')).toBeInTheDocument()

    const low = screen.getByRole('region', { name: 'Low stock: print next' })
    expect(within(low).getByText('17 more')).toBeInTheDocument()
    expect(within(low).getByText('₹10.18')).toBeInTheDocument()

    expect(within(screen.getByRole('region', { name: 'Low spools' })).getByText('60 g')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Rejects, last 30 days' })).getByText('10.0%')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Stock ledger check' })).getByText(/All lots match/)).toBeInTheDocument()
    const orders = screen.getByRole('region', { name: 'Orders' })
    expect(within(orders).getByText('3')).toHaveClass('big-number') // ready_to_pack
    expect(within(orders).getByText('ready to pack')).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Stock value' })).getByText('₹91.62')).toBeInTheDocument()
  })

  it('shows Production only its sections and no cost', async () => {
    mockApi(routes(PRODUCTION, PRODUCTION_DASH))
    renderApp('/', { token: 't' })
    await screen.findByRole('region', { name: 'Printing now' })
    expect(screen.queryByRole('region', { name: 'Orders' })).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Stock value' })).not.toBeInTheDocument()
    expect(screen.queryByText('Unit cost')).not.toBeInTheDocument()
    expect(screen.queryByText(/₹/)).not.toBeInTheDocument()
    expect(screen.getByText('The nightly check has not run yet.')).toBeInTheDocument()
  })

  it('links a low-stock product to the plan form with it chosen', async () => {
    mockApi(routes(PRODUCTION, PRODUCTION_DASH))
    const { user } = renderApp('/', { token: 't' })
    const link = await screen.findByRole('link', { name: 'Plan batch of DSK-001' })
    expect(link).toHaveAttribute('href', '/batches/new?product=10')
    await user.click(link)
    await waitFor(() => expect(screen.getByLabelText('Product')).toHaveValue('10'))
  })

  it('highlights a ledger mismatch', async () => {
    mockApi(routes(OWNER, { ...OWNER_DASH, ledger: { at: '2026-11-25T01:30:00Z', count: 2, mismatch: true } }))
    renderApp('/', { token: 't' })
    const ledger = await screen.findByRole('region', { name: 'Stock ledger check' })
    expect(within(ledger).getByText(/Mismatch: 2 lots do not match the ledger/)).toHaveClass('alert-text')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument() // a standing state does not interrupt
  })

  it('lists the orders in production with their batches, flagging plates without a printer', async () => {
    const dash: Dashboard = {
      ...PRODUCTION_DASH,
      orders_in_production: {
        count: 25,
        orders: [
          {
            id: 7, order_no: 'MST-10003', customer: 'Anu', status: 'in_production', placed_at: '2026-12-05T05:00:00Z',
            days: 5, not_in_batch: 1, preparing: 2,
            batches: [
              { id: 9, batch_no: 'MSM-20261210-01', product: 'LTH-A5', units: 2, status: 'planned', has_printer: false },
              { id: 10, batch_no: 'MSM-20261210-02', product: 'LTH-A5', units: 1, status: 'in_progress', has_printer: true },
            ],
          },
        ],
      },
    }
    mockApi(routes(OWNER, dash))
    renderApp('/', { token: 't' })
    const card = await screen.findByRole('region', { name: 'Orders in production' })
    const row = within(card).getByRole('link', { name: 'MST-10003' }).closest('tr')!
    expect(within(row).getByRole('link', { name: 'MST-10003' })).toHaveAttribute('href', '/orders/7')
    expect(within(row).getByRole('link', { name: 'MSM-20261210-01' })).toHaveAttribute('href', '/batches/9')
    expect(within(row).getAllByText('no printer')).toHaveLength(1)
    expect(within(row).getByRole('link', { name: '1 not in a batch' })).toHaveAttribute('href', '/orders/7')
    expect(within(row).getByText('2 being prepared')).toBeInTheDocument()
    expect(within(row).getByText('5 days')).toBeInTheDocument()
    expect(within(card).getByText(/The 1 oldest of 25\./)).toBeInTheDocument()
  })

  it('says when no order is being made', async () => {
    mockApi(routes(PRODUCTION, { ...PRODUCTION_DASH, orders_in_production: { count: 0, orders: [] } }))
    renderApp('/', { token: 't' })
    const card = await screen.findByRole('region', { name: 'Orders in production' })
    expect(within(card).getByText('No made-to-order order is being made.')).toBeInTheDocument()
  })

  it('shows Production the batches without order links or customers', async () => {
    const order = {
      id: 7, order_no: 'MST-10003', customer: null, status: 'confirmed', placed_at: '2026-12-09T05:00:00Z', days: 1,
      not_in_batch: 1, preparing: 0,
      batches: [{ id: 9, batch_no: 'MSM-20261210-01', product: 'LTH-A5', units: 1, status: 'planned' as const, has_printer: true }],
    }
    mockApi(routes(PRODUCTION, { ...PRODUCTION_DASH, orders_in_production: { count: 1, orders: [order] } }))
    renderApp('/', { token: 't' })
    const card = await screen.findByRole('region', { name: 'Orders in production' })
    expect(within(card).getByText('MST-10003')).toBeInTheDocument()
    expect(within(card).queryByRole('link', { name: 'MST-10003' })).not.toBeInTheDocument()
    expect(within(card).queryByRole('link', { name: '1 not in a batch' })).not.toBeInTheDocument()
    expect(within(card).getByRole('link', { name: 'MSM-20261210-01' })).toBeInTheDocument()
    expect(within(card).getByText('1 day')).toBeInTheDocument()
    expect(within(card).queryByText('no printer')).not.toBeInTheDocument()
  })

  it('says when sections are empty', async () => {
    mockApi(
      routes(PRODUCTION, { ...PRODUCTION_DASH, printing_now: [], printers: [], low_stock: [], low_spools: [], reject_rate: [] }),
    )
    renderApp('/', { token: 't' })
    expect(await screen.findByText('Nothing is printing.')).toBeInTheDocument()
    expect(screen.getByText('No active printers.')).toBeInTheDocument()
    expect(screen.getByText('No product is below its reorder level.')).toBeInTheDocument()
    expect(screen.getByText('No spool is running low.')).toBeInTheDocument()
    expect(screen.getByText("No QC'd batches in the last 30 days.")).toBeInTheDocument()
  })

  it('refreshes on demand and retries after an error', async () => {
    let calls = 0
    mockApi(
      routes(OWNER, () => {
        calls += 1
        if (calls === 1) return apiError(503, 'error', 'Service unavailable')
        return { body: calls === 2 ? OWNER_DASH : { ...OWNER_DASH, stock_value: '120.00' } }
      }),
    )
    const { user } = renderApp('/', { token: 't' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Service unavailable')
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('₹91.62')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Refresh' }))
    expect(await screen.findByText('₹120.00')).toBeInTheDocument() // new data replaces the old
    expect(calls).toBe(3)
  })

  it('keeps the dashboard and explains missing plan links when products fail', async () => {
    let up = false
    mockApi(
      routes(OWNER, OWNER_DASH, {
        'GET /products/': () => (up ? { body: page([DINO]) } : apiError(503, 'error', 'Service unavailable')),
      }),
    )
    const { user } = renderApp('/', { token: 't' })
    expect(await screen.findByText(/Plan links are missing/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Plan batch of/ })).not.toBeInTheDocument()
    up = true
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('link', { name: 'Plan batch of DSK-001' })).toBeInTheDocument()
  })

  it('keeps the unit cost column for the Owner when a cost is unknown', async () => {
    mockApi(
      routes(OWNER, {
        ...OWNER_DASH,
        low_stock: [{ product: 'DSK-001', name: 'Desk dino', available: 0, reorder_level: 12, print_more: 24, unit_cost: null }],
      }),
    )
    renderApp('/', { token: 't' })
    const low = await screen.findByRole('region', { name: 'Low stock: print next' })
    expect(within(low).getByText('Unit cost')).toBeInTheDocument()
    expect(within(low).getByText('—')).toBeInTheDocument()
  })
})
