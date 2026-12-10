import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Batch, HoneycombUnit, LithophaneUnit, Printer, Product } from '../../api/types'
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
const HONEY: Product = { ...DINO, id: 12, sku: 'HONEYCOMB', name: 'Honeycomb art', category: 'honeycomb', tracking_level: 'unit' }

function batch(over: Partial<Batch>): Batch {
  return {
    id: 1, batch_no: 'MSM-20261125-P1-01', product: 10, qty_planned: 10, qty_good: 9, qty_rejected: 1,
    status: 'closed', started_at: '2026-11-25T04:30:00Z', ended_at: '2026-11-25T06:30:00Z', lithophane_units: [],
    assignments: [{ printer: 1, printer_code: 'A1-01', slot_spools: {}, assigned_at: '2026-11-25T04:00:00Z' }], ...over,
  }
}

const LOOKUPS = {
  'GET /printers/': { body: page(PRINTERS) },
  'GET /products/': { body: page([DINO, LITHO, HONEY]) },
}

describe('batches list', () => {
  it('shows codes and SKUs, and filters by status', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      ...LOOKUPS,
      'GET /batches/': (call) => ({
        body: page(
          call.query.get('status') === 'in_progress'
            ? [batch({ id: 2, batch_no: 'MSM-20261125-02', status: 'in_progress', ended_at: null, assignments: [] })]
            : [batch({})],
        ),
      }),
    })
    const { user } = renderApp('/batches', { token: 't' })
    const row = (await screen.findByText('MSM-20261125-P1-01')).closest('tr')!
    expect(within(row).getByText('A1-01')).toBeInTheDocument()
    expect(within(row).getByText('DSK-001 Desk dino')).toBeInTheDocument()
    expect(within(row).getByText('closed')).toBeInTheDocument()

    await user.click(screen.getByRole('link', { name: 'In progress' }))
    expect(await screen.findByText('MSM-20261125-02')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'In progress' })).toHaveAttribute('aria-current', 'page')
    expect(calls.filter((c) => c.path === '/batches/').at(-1)!.query.get('status')).toBe('in_progress')
  })

  it('offers the first page when a page is out of range', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      ...LOOKUPS,
      'GET /batches/': (call) =>
        call.query.get('page') === '5' ? apiError(404, 'not_found', 'Invalid page.') : { body: page([batch({})]) },
    })
    const { user } = renderApp('/batches?page=5', { token: 't' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Invalid page.')
    expect(screen.queryByText('No batches yet. Plan the first one.')).not.toBeInTheDocument()
    await user.click(screen.getByRole('link', { name: 'Go to the first page' }))
    expect(await screen.findByText('MSM-20261125-P1-01')).toBeInTheDocument()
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
    await screen.findByLabelText('Product')
    await user.selectOptions(screen.getByLabelText('Product'), '10')
    await user.type(screen.getByLabelText('Target quantity'), '12')
    await user.click(screen.getByRole('button', { name: 'Plan batch' }))

    expect(await screen.findByRole('heading', { name: 'MSM-20261125-P1-02' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ product: 10, qty_planned: 12 })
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
    await screen.findByLabelText('Product')
    await user.selectOptions(screen.getByLabelText('Product'), '11')
    expect(screen.queryByLabelText('Target quantity')).not.toBeInTheDocument()
    const picker = await screen.findByRole('group', { name: 'Lithophane units on this plate' })
    expect(within(picker).getByText('reprint')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Plan batch' })).toBeDisabled()
    await user.click(within(picker).getByRole('checkbox', { name: /LP-0001/ }))
    await user.click(within(picker).getByRole('checkbox', { name: /LP-0002/ }))
    await user.click(screen.getByRole('button', { name: 'Plan batch of 2' }))

    expect(await screen.findByRole('heading', { name: 'MSM-20261125-P1-03' })).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/lithophane/')!.query.get('plannable_for')).toBe('11')
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ product: 11, lithophane_units: [21, 22] })
  })

  it('picks built honeycomb pieces for a honeycomb product', async () => {
    const piece = (id: number, code: string, batch: HoneycombUnit['batch'] = null): HoneycombUnit => ({
      id, unit_code: code, status: 'built', legacy_number: null, batch, product: 12,
      order: { id: 7, order_no: 'MST-10007', status: 'confirmed' },
      frame: { name: 'Large', shape: 'rect', orient: 'portrait', outer_mm: null },
      thumb_url: null, photo_deleted_at: null, created_at: '2026-12-04T10:00:00Z',
    })
    const created = batch({ id: 9, batch_no: 'MSM-20261210-01', product: 12, qty_planned: 2, status: 'planned', honeycomb_units: ['HC-0001', 'HC-0002'] })
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      ...LOOKUPS,
      'GET /honeycomb/units/': {
        body: page([piece(31, 'HC-0001'), piece(32, 'HC-0002', { id: 4, batch_no: 'MSM-1', status: 'closed' })]),
      },
      'POST /batches/': { status: 201, body: created },
      'GET /batches/9/': { body: created },
    })
    const { user } = renderApp('/batches/new', { token: 't' })
    await screen.findByLabelText('Product')
    await user.selectOptions(screen.getByLabelText('Product'), '12')
    const picker = await screen.findByRole('group', { name: 'Honeycomb pieces on this plate' })
    expect(within(picker).getByText('reprint')).toBeInTheDocument()
    expect(within(picker).getAllByText('MST-10007', { exact: false })).toHaveLength(2)
    await user.click(within(picker).getByRole('checkbox', { name: /HC-0001/ }))
    await user.click(within(picker).getByRole('checkbox', { name: /HC-0002/ }))
    await user.click(screen.getByRole('button', { name: 'Plan batch of 2' }))

    expect(await screen.findByRole('heading', { name: 'MSM-20261210-01' })).toBeInTheDocument()
    expect(screen.getByText('HC-0001, HC-0002')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/honeycomb/units/')!.query.get('plannable_for')).toBe('12')
    expect(calls.some((c) => c.path === '/lithophane/')).toBe(false)
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ product: 12, honeycomb_units: [31, 32] })
  })

  it('shows API errors on the right input or in the banner', async () => {
    let answer = apiError(400, 'validation_error', 'Some inputs are not valid', {
      qty_planned: ['Ensure this value is greater than or equal to 1.'],
    })
    mockApi({ 'GET /me/': { body: OWNER }, ...LOOKUPS, 'POST /batches/': () => answer })
    const { user } = renderApp('/batches/new', { token: 't' })
    await screen.findByLabelText('Product')
    await user.selectOptions(screen.getByLabelText('Product'), '10')
    await user.type(screen.getByLabelText('Target quantity'), '0')
    await user.click(screen.getByRole('button', { name: 'Plan batch' }))
    expect(await screen.findByLabelText('Target quantity')).toHaveAccessibleDescription(/greater than or equal to 1/)

    answer = apiError(409, 'batch_no_unavailable', 'Could not issue a batch number; try again')
    await user.click(screen.getByRole('button', { name: 'Plan batch' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not issue a batch number')
  })

  it('shows unit errors under the picker and reloads it', async () => {
    const unit: LithophaneUnit = {
      id: 21, unit_code: 'LP-0001', order: 5, order_no: 'MST-10003', product: 11, status: 'approved', size: 'A5',
      approved_at: '2026-11-24T10:00:00Z', batch: null,
    }
    let listed = [unit]
    let answer = apiError(409, 'unit_in_other_batch', 'LP-0001 is already in batch MSM-20261125-P2-01', {
      unit: 'LP-0001', batch: 'MSM-20261125-P2-01',
    })
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      ...LOOKUPS,
      'GET /lithophane/': () => ({ body: page(listed) }),
      'POST /batches/': () => {
        listed = [] // someone else planned it
        return answer
      },
    })
    const { user } = renderApp('/batches/new', { token: 't' })
    await screen.findByLabelText('Product')
    await user.selectOptions(screen.getByLabelText('Product'), '11')
    await user.click(await screen.findByRole('checkbox', { name: /LP-0001/ }))
    await user.click(screen.getByRole('button', { name: 'Plan batch of 1' }))

    const picker = screen.getByRole('group', { name: 'Lithophane units on this plate' })
    expect(await within(picker).findByText(/already in batch MSM-20261125-P2-01/)).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(await within(picker).findByText('No approved units are waiting for this product.')).toBeInTheDocument()
    expect(calls.filter((c) => c.path === '/lithophane/')).toHaveLength(2)
    expect(await screen.findByRole('button', { name: 'Plan batch' })).toBeDisabled() // the stale tick was dropped

    answer = apiError(400, 'validation_error', 'Some inputs are not valid', { lithophane_units: ['This list may not be empty.'] })
    listed = [unit]
  })

  it('shows a units_required message under the picker', async () => {
    const unit: LithophaneUnit = {
      id: 21, unit_code: 'LP-0001', order: 5, order_no: 'MST-10003', product: 11, status: 'approved', size: 'A5',
      approved_at: null, batch: null,
    }
    mockApi({
      'GET /me/': { body: OWNER },
      ...LOOKUPS,
      'GET /lithophane/': { body: page([unit]) },
      'POST /batches/': apiError(400, 'units_required', 'List the lithophane units on this plate', {
        lithophane_units: ['This field is required.'],
      }),
    })
    const { user } = renderApp('/batches/new', { token: 't' })
    await screen.findByLabelText('Product')
    await user.selectOptions(screen.getByLabelText('Product'), '11')
    await user.click(await screen.findByRole('checkbox', { name: /LP-0001/ }))
    await user.click(screen.getByRole('button', { name: 'Plan batch of 1' }))
    const picker = screen.getByRole('group', { name: 'Lithophane units on this plate' })
    expect(await within(picker).findByText('List the lithophane units on this plate')).toBeInTheDocument()
  })

  it('does not show the previous product units while switching', async () => {
    const other: Product = { ...LITHO, id: 12, sku: 'LTH-A4', name: 'Lithophane A4' }
    const a5: LithophaneUnit = {
      id: 21, unit_code: 'LP-0001', order: 5, order_no: 'MST-10003', product: 11, status: 'approved', size: 'A5',
      approved_at: null, batch: null,
    }
    let release: () => void = () => {}
    const slow = new Promise<void>((resolve) => {
      release = resolve
    })
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /printers/': { body: page(PRINTERS) },
      'GET /products/': { body: page([DINO, LITHO, other]) },
      'GET /lithophane/': (call) => (call.query.get('plannable_for') === '11' ? { body: page([a5]) } : { body: page([]) }),
    })
    const { user } = renderApp('/batches/new', { token: 't' })
    await user.selectOptions(await screen.findByLabelText('Product'), '11')
    expect(await screen.findByRole('checkbox', { name: /LP-0001/ })).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Product'), '12')
    expect(screen.queryByRole('checkbox', { name: /LP-0001/ })).not.toBeInTheDocument()
    release()
    await slow
    expect(await screen.findByText('No approved units are waiting for this product.')).toBeInTheDocument()
  })

  it('needs a quantity before planning a stock product', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, ...LOOKUPS })
    const { user } = renderApp('/batches/new', { token: 't' })
    await screen.findByLabelText('Product')
    await user.selectOptions(screen.getByLabelText('Product'), '10')
    expect(screen.getByRole('button', { name: 'Plan batch' })).toBeDisabled()
    await user.type(screen.getByLabelText('Target quantity'), '3')
    expect(screen.getByRole('button', { name: 'Plan batch' })).toBeEnabled()
  })

  it('ignores a link to an inactive product', async () => {
    const retired: Product = { ...DINO, id: 13, sku: 'OLD-001', active: false }
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /printers/': { body: page(PRINTERS) },
      'GET /products/': { body: page([DINO, retired]) },
    })
    renderApp('/batches/new?product=13', { token: 't' })
    expect(await screen.findByLabelText('Product')).toHaveValue('')
    expect(screen.queryByLabelText(/Quantity on the plate|Target quantity/)).not.toBeInTheDocument()
  })

  it('ticks the units from an order link', async () => {
    const unit = (id: number, code: string): LithophaneUnit => ({
      id, unit_code: code, order: 5, order_no: 'MST-10003', product: 11, status: 'approved', size: 'A5',
      approved_at: '2026-11-24T10:00:00Z', batch: null,
    })
    mockApi({ 'GET /me/': { body: OWNER }, ...LOOKUPS, 'GET /lithophane/': { body: page([unit(21, 'LP-0001'), unit(22, 'LP-0002')]) } })
    renderApp('/batches/new?product=11&units=22,999', { token: 't' })
    const picker = await screen.findByRole('group', { name: 'Lithophane units on this plate' })
    await waitFor(() => expect(within(picker).getByRole('checkbox', { name: /LP-0002/ })).toBeChecked())
    expect(within(picker).getByRole('checkbox', { name: /LP-0001/ })).not.toBeChecked()
    expect(await screen.findByRole('button', { name: 'Plan batch of 1' })).toBeEnabled() // 999 is not listed: dropped
  })

  it('preselects the product from the link', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, ...LOOKUPS })
    renderApp('/batches/new?product=10', { token: 't' })
    await waitFor(() => expect(screen.getByLabelText('Product')).toHaveValue('10'))
    expect(screen.getByLabelText('Target quantity')).toBeInTheDocument()
  })
})
