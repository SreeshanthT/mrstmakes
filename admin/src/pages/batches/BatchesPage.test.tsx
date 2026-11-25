import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Batch, LithophaneUnit, Printer, Product } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const PRINTERS: Printer[] = [
  { id: 1, code: 'A1-01', name: 'Bambu Lab A1', model: 'A1', serial_no: '', status: 'free', avg_watts: 100, active: true },
  { id: 2, code: 'A1-02', name: 'Second A1', model: 'A1', serial_no: '', status: 'busy', avg_watts: 100, active: true },
  { id: 3, code: 'OLD-01', name: 'Retired', model: '', serial_no: '', status: 'free', avg_watts: 100, active: false },
]
const DINO: Product = {
  id: 10, sku: 'DSK-001', name: 'Desk dino', category: 'decor', tracking_level: 'batch', base_price: '149.00',
  reorder_level: 12, active: true,
}
const LITHO: Product = { ...DINO, id: 11, sku: 'LTH-A5', name: 'Lithophane A5', category: 'lithophane', tracking_level: 'unit' }

function batch(over: Partial<Batch>): Batch {
  return {
    id: 1, batch_no: 'MSM-20261125-P1-01', printer: 1, product: 10, qty_planned: 10, qty_good: 9, qty_rejected: 1,
    status: 'qc_done', started_at: '2026-11-25T04:30:00Z', ended_at: '2026-11-25T06:30:00Z', lithophane_units: [],
    ...over,
  }
}

const LOOKUPS = {
  'GET /printers/': { body: page(PRINTERS) },
  'GET /products/': { body: page([DINO, LITHO]) },
}

describe('batches list', () => {
  it('shows codes and SKUs, and filters by status', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      ...LOOKUPS,
      'GET /batches/': (call) => ({
        body: page(
          call.query.get('status') === 'printing'
            ? [batch({ id: 2, batch_no: 'MSM-20261125-P2-01', printer: 2, status: 'printing', ended_at: null })]
            : [batch({})],
        ),
      }),
    })
    const { user } = renderApp('/batches', { token: 't' })
    const row = (await screen.findByText('MSM-20261125-P1-01')).closest('tr')!
    expect(within(row).getByText('A1-01')).toBeInTheDocument()
    expect(within(row).getByText('DSK-001 Desk dino')).toBeInTheDocument()
    expect(within(row).getByText('qc done')).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'Printing' }))
    expect(await screen.findByText('MSM-20261125-P2-01')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Printing' })).toHaveAttribute('aria-current', 'page')
    expect(calls.filter((c) => c.path === '/batches/').at(-1)!.query.get('status')).toBe('printing')
  })

  it('pages with Next and Previous', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      ...LOOKUPS,
      'GET /batches/': (call) =>
        call.query.get('page') === '2'
          ? { body: { count: 26, next: null, previous: 'http://x/api/v1/batches/', results: [batch({ id: 26, batch_no: 'B-26' })] } }
          : { body: { count: 26, next: 'http://x/api/v1/batches/?page=2', previous: null, results: [batch({})] } },
    })
    const { user } = renderApp('/batches', { token: 't' })
    await screen.findByText('MSM-20261125-P1-01')
    expect(screen.getByRole('button', { name: 'Previous' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Next' }))
    expect(await screen.findByText('B-26')).toBeInTheDocument()
    expect(screen.getByText(/Page 2/)).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/batches/').at(-1)!.query.get('page')).toBe('2')
  })
})

describe('plan batch', () => {
  it('plans a batch of a stock product and opens it', async () => {
    const created = batch({ id: 7, batch_no: 'MSM-20261125-P1-02', status: 'planned', started_at: null, ended_at: null })
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      ...LOOKUPS,
      'POST /batches/': { status: 201, body: created },
      'GET /batches/7/': { body: created },
    })
    const { user } = renderApp('/batches/new', { token: 't' })
    const printer = await screen.findByLabelText('Printer')
    expect(within(printer).queryByText(/OLD-01/)).not.toBeInTheDocument() // inactive printers are hidden
    await user.selectOptions(printer, '1')
    await user.selectOptions(screen.getByLabelText('Product'), '10')
    await user.type(screen.getByLabelText('Quantity on the plate'), '12')
    await user.click(screen.getByRole('button', { name: 'Plan batch' }))

    expect(await screen.findByRole('heading', { name: 'MSM-20261125-P1-02' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ printer: 1, product: 10, qty_planned: 12 })
  })

  it('picks lithophane units instead of a quantity', async () => {
    const units: LithophaneUnit[] = [
      { id: 21, unit_code: 'LP-0001', order: 5, order_no: 'MST-10003', product: 11, status: 'approved', size: 'A5', approved_at: '2026-11-24T10:00:00Z', batch: null },
      { id: 22, unit_code: 'LP-0002', order: 5, order_no: 'MST-10003', product: 11, status: 'rejected', size: 'A5', approved_at: '2026-11-24T10:00:00Z', batch: 3 },
    ]
    const created = batch({ id: 8, batch_no: 'MSM-20261125-P1-03', product: 11, qty_planned: 2, status: 'planned', lithophane_units: ['LP-0001', 'LP-0002'] })
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      ...LOOKUPS,
      'GET /lithophane/': { body: page(units) },
      'POST /batches/': { status: 201, body: created },
      'GET /batches/8/': { body: created },
    })
    const { user } = renderApp('/batches/new', { token: 't' })
    await user.selectOptions(await screen.findByLabelText('Printer'), '1')
    await user.selectOptions(screen.getByLabelText('Product'), '11')
    expect(screen.queryByLabelText('Quantity on the plate')).not.toBeInTheDocument()
    const picker = await screen.findByRole('group', { name: 'Lithophane units on this plate' })
    expect(within(picker).getByText('reprint')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Plan batch' })).toBeDisabled()
    await user.click(within(picker).getByRole('checkbox', { name: /LP-0001/ }))
    await user.click(within(picker).getByRole('checkbox', { name: /LP-0002/ }))
    await user.click(screen.getByRole('button', { name: 'Plan batch of 2' }))

    expect(await screen.findByRole('heading', { name: 'MSM-20261125-P1-03' })).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/lithophane/')!.query.get('plannable_for')).toBe('11')
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ printer: 1, product: 11, lithophane_units: [21, 22] })
  })

  it('shows API errors on the right input or in the banner', async () => {
    let answer = apiError(400, 'validation_error', 'Some inputs are not valid', {
      qty_planned: ['Ensure this value is greater than or equal to 1.'],
    })
    mockApi({ 'GET /me/': { body: OWNER }, ...LOOKUPS, 'POST /batches/': () => answer })
    const { user } = renderApp('/batches/new', { token: 't' })
    await user.selectOptions(await screen.findByLabelText('Printer'), '2')
    await user.selectOptions(screen.getByLabelText('Product'), '10')
    await user.type(screen.getByLabelText('Quantity on the plate'), '0')
    await user.click(screen.getByRole('button', { name: 'Plan batch' }))
    expect(await screen.findByLabelText('Quantity on the plate')).toHaveAccessibleDescription(/greater than or equal to 1/)

    answer = apiError(409, 'batch_no_unavailable', 'Could not issue a batch number; try again')
    await user.click(screen.getByRole('button', { name: 'Plan batch' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not issue a batch number')
  })

  it('preselects the product from the link', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, ...LOOKUPS })
    renderApp('/batches/new?product=10', { token: 't' })
    await waitFor(() => expect(screen.getByLabelText('Product')).toHaveValue('10'))
    expect(screen.getByLabelText('Quantity on the plate')).toBeInTheDocument()
  })
})
