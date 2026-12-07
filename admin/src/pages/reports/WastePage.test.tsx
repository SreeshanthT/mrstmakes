import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { PartLot, Product, ProductPart, WasteReport } from '../../api/types'
import { mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const DINO: Product = { id: 10, sku: 'DINO-01', name: 'Dino', category: 'toy', tracking_level: 'batch', base_price: '0', reorder_level: 0, active: true }
const REPORT: WasteReport = {
  from: '2026-11-01', to: '2026-11-29', total: '42.50', print_cost: '500.00', share_pct: '8.5',
  parts: [
    { product: 10, sku: 'DINO-01', part: 22, name: 'Leg', unmatched: false, rejected: 3, rejected_cost: '6.00', skipped: 1,
      skipped_cost: '2.00', scrapped: 2, scrapped_cost: '4.00', total: '12.00' },
  ],
  failed_runs: [{ product: 10, sku: 'DINO-01', failed_runs: 1, failed_cost: '30.50' }],
}

describe('waste report', () => {
  it('shows the waste of the period and filters by date and product', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /products/': { body: page([DINO]) },
      'GET /reports/waste/': { body: REPORT },
    })
    const { user } = renderApp('/reports/waste', { token: 't' })
    expect(await screen.findByText(/of ₹500.00 printed/)).toHaveTextContent('Waste ₹42.50 of ₹500.00 printed (8.5%)')
    const row = within(screen.getByRole('table', { name: 'Waste by part' })).getByRole('row', { name: /Leg/ })
    expect(row).toHaveTextContent('₹12.00')
    expect(screen.getByText('DINO-01: 1 print, ₹30.50')).toBeInTheDocument()
    const first = calls.find((c: Call) => c.path === '/reports/waste/')!
    expect(first.query.get('from')).toMatch(/^\d{4}-\d{2}-01$/)
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-10-01' } })
    await user.selectOptions(screen.getByLabelText('Product'), '10')
    await waitFor(() => {
      const last = calls.filter((c: Call) => c.path === '/reports/waste/').at(-1)!
      expect(last.query.get('from')).toBe('2026-10-01')
      expect(last.query.get('product')).toBe('10')
    })
  })

  it('is not in the menu without the costs permission', async () => {
    mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /dashboard/': { body: {} } })
    renderApp('/', { token: 't' })
    await screen.findAllByRole('link')
    expect(screen.queryByRole('link', { name: 'Waste' })).not.toBeInTheDocument()
  })
})

describe('parts stock on the product page', () => {
  const PARTS: ProductPart[] = [{ id: 22, product: 10, name: 'Leg', qty_per_product: 4, weight_g: '5', active: true, aliases: [] }]
  const LOT: PartLot = { id: 7, part: 22, part_name: 'Leg', product: 10, sku: 'DINO-01', batch: 9, batch_no: 'MSM-20261129-01', on_hand: 5, unit_cost: '2.00', created_at: '' }

  it('lists leftover parts and scraps some for the Owner', async () => {
    let lots = [LOT]
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /products/10/': { body: DINO },
      'GET /products/10/parts/': { body: PARTS },
      'GET /part-stock/': () => ({ body: page(lots) }),
      'POST /part-stock/7/scrap/': () => {
        lots = [{ ...LOT, on_hand: 3 }]
        return { body: lots[0] }
      },
    })
    const { user } = renderApp('/products/10', { token: 't' })
    const item = await screen.findByText(/from MSM-20261129-01/)
    expect(item.closest('li')).toHaveTextContent('5 Leg from MSM-20261129-01 · ₹2.00 each')
    const query = calls.find((c: Call) => c.path === '/part-stock/')!.query
    expect([query.get('product'), query.get('in_stock')]).toEqual(['10', 'true'])
    await user.click(screen.getByRole('button', { name: 'Scrap Leg from lot 7' }))
    const form = screen.getByRole('group', { name: 'Scrap lot 7' })
    await user.clear(within(form).getByLabelText('How many'))
    await user.type(within(form).getByLabelText('How many'), '2')
    await user.type(within(form).getByLabelText('Why'), 'broken')
    await user.click(within(form).getByRole('button', { name: 'Scrap parts' }))
    await waitFor(() => expect(screen.getByText(/from MSM-20261129-01/).closest('li')).toHaveTextContent(/^3 Leg/))
    expect(calls.find((c: Call) => c.path === '/part-stock/7/scrap/')!.body).toEqual({ qty: 2, reason: 'broken' })
  })

  it('shows the parts but no scrap or cost to the Production Manager', async () => {
    mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /products/10/': { body: DINO },
      'GET /products/10/parts/': { body: PARTS },
      'GET /part-stock/': { body: page([{ ...LOT, unit_cost: undefined }]) },
    })
    renderApp('/products/10', { token: 't' })
    await screen.findByText(/from MSM-20261129-01/)
    expect(screen.queryByRole('button', { name: /Scrap/ })).not.toBeInTheDocument()
    expect(screen.queryByText(/each/)).not.toBeInTheDocument()
  })
})
