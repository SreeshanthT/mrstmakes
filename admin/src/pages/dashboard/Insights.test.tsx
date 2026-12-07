import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Dashboard, SalesInsight } from '../../api/types'
import { mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, SUPPORT, renderApp } from '../../test/render'

const day = (n: number, revenue: string, orders: number) => ({ date: `2026-12-0${n}`, orders, revenue })
const SALES: SalesInsight = {
  days: 7, from: '2026-12-01', to: '2026-12-07',
  today: { orders: 1, units: 2, revenue: '236.00' },
  period: { orders: 3, units: 5, revenue: '1500.00' },
  previous: { orders: 2, units: 2, revenue: '1000.00' },
  daily: [day(1, '0.00', 0), day(2, '500.00', 1), day(3, '0.00', 0), day(4, '0.00', 0), day(5, '764.00', 1), day(6, '0.00', 0), day(7, '236.00', 1)],
  by_channel: [{ channel: 'website', orders: 2, revenue: '1000.00' }, { channel: 'whatsapp', orders: 1, revenue: '500.00' }],
  by_kind: [{ kind: 'stocked', units: 4, value: '800.00' }, { kind: 'lithophane', units: 1, value: '500.00' }],
  top_products: [{ product: 7, sku: 'DINO-01', name: 'Dino', units: 4, value: '800.00' }],
}
const FULL: Dashboard = {
  role: 'Owner',
  sales: SALES,
  stock: {
    out_of_stock: { count: 1, rows: [{ product: 8, sku: 'CUBE-01', name: 'Cube', available: 0, in_shop: true }] },
    never_stocked: { count: 0, rows: [] },
    not_selling: { count: 0, rows: [] },
  },
  margin: { value: '1300.00', costed_value: '800.00', cost: '320.00', gross_margin: '480.00', margin_pct: '60.0',
    costed_pct: '61.5', waste: '40.00', waste_share_pct: '5.0' },
  pending: { unpaid: { count: 2, oldest: '2026-12-04T05:00:00Z' }, to_collect: { count: 3, oldest: null }, to_confirm: { count: 0, oldest: null }, lithophane_units: { approved: 1 } },
}

function routes(me: object, dashboard: Dashboard) {
  return {
    'GET /me/': { body: me }, 'GET /dashboard/': { body: dashboard }, 'GET /products/': { body: page([]) },
    'GET /printers/': { body: page([]) }, 'GET /runs/': { body: page([]) },
  }
}

describe('dashboard insights', () => {
  it('shows the tiles, the daily chart with its table, the breakdowns and the lists', async () => {
    mockApi(routes(OWNER, FULL))
    const { user } = renderApp('/', { token: 't' })
    const tiles = await screen.findByRole('region', { name: 'Sales and stock' })
    expect(within(tiles).getByText('₹1,500')).toBeInTheDocument()
    // revenue 1,500 vs 1,000 and orders 3 vs 2: both up 50%
    expect(within(tiles).getAllByText(/50%/).map((e) => e.textContent)).toEqual(['▲ 50% vs previous period', '▲ 50% vs previous period'])
    expect(within(tiles).getByText('60.0%')).toBeInTheDocument()

    const chart = screen.getByRole('region', { name: 'Revenue per day' })
    expect(within(chart).getByRole('img', { name: /Revenue per day/ })).toBeInTheDocument()
    expect(chart.querySelectorAll('.viz-bar')).toHaveLength(3) // days with no sales draw nothing
    await user.click(within(chart).getByText('Show as a table'))
    const rows = within(within(chart).getByRole('table')).getAllByRole('row')
    expect(rows).toHaveLength(8)
    expect(rows[5]).toHaveTextContent('2026-12-051₹764.00')

    const kinds = screen.getByRole('list', { name: 'Items by kind' })
    expect(within(kinds).getByText('From stock')).toBeInTheDocument()
    const out = screen.getByRole('region', { name: 'Out of stock' })
    expect(within(out).getByRole('link', { name: 'CUBE-01' })).toHaveAttribute('href', '/stock/8')
    expect(within(out).getByText('In shop')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Waiting' })).toHaveTextContent('2 waiting for online payment')
    expect(screen.getByRole('region', { name: 'Waiting' })).toHaveTextContent('3 to collect payment (offline)')
    expect(within(out).getByRole('link', { name: 'Plan a batch' })).toHaveAttribute('href', '/batches/new?product=8')
  })

  it('asks for another period and keeps it in the URL', async () => {
    const { calls } = mockApi(routes(OWNER, FULL))
    const { user } = renderApp('/', { token: 't' })
    await screen.findByRole('region', { name: 'Sales and stock' })
    expect(calls.find((c) => c.path === '/dashboard/')?.query.get('days')).toBe('30')
    await user.click(screen.getByRole('button', { name: '7 days' }))
    expect(calls.filter((c) => c.path === '/dashboard/').at(-1)?.query.get('days')).toBe('7')
    expect(screen.getByRole('button', { name: '7 days' })).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows only the sections the role was given', async () => {
    mockApi(routes(PRODUCTION, { role: 'Production Manager', stock: FULL.stock }))
    renderApp('/', { token: 't' })
    expect(await screen.findByRole('region', { name: 'Out of stock' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Revenue per day' })).not.toBeInTheDocument()
    expect(screen.queryByText('Gross margin')).not.toBeInTheDocument()
  })
})

describe('dashboard insights edge cases', () => {
  it('shows a fall, no change without a previous period, and an empty chart', async () => {
    const quiet: SalesInsight = {
      ...SALES, period: { orders: 1, units: 1, revenue: '500.00' }, previous: { orders: 0, units: 0, revenue: '1000.00' },
      daily: SALES.daily.map((d) => ({ ...d, orders: 0, revenue: '0.00' })),
    }
    mockApi(routes(OWNER, { role: 'Owner', sales: quiet }))
    renderApp('/', { token: 't' })
    const tiles = await screen.findByRole('region', { name: 'Sales and stock' })
    expect(within(tiles).getByText(/50%/)).toHaveTextContent('▼ 50% vs previous period')
    expect(within(tiles).getAllByText(/vs previous period/)).toHaveLength(1) // orders had no previous period
    expect(within(screen.getByRole('region', { name: 'Revenue per day' })).getByText('No sales in this period.')).toBeInTheDocument()
  })

  it('offers no Plan a batch to a role that cannot plan', async () => {
    const SUPPORT_HOME = { ...SUPPORT, permissions: [...SUPPORT.permissions, 'production.view_printbatch', 'catalog.view_printer'] }
    mockApi(routes(SUPPORT_HOME, { role: 'Support', stock: FULL.stock }))
    renderApp('/', { token: 't' })
    const out = await screen.findByRole('region', { name: 'Out of stock' })
    expect(within(out).getByRole('link', { name: 'CUBE-01' })).toBeInTheDocument()
    expect(within(out).queryByRole('link', { name: 'Plan a batch' })).not.toBeInTheDocument()
  })
})
