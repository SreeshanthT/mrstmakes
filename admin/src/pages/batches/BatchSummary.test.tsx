import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Batch, BatchSummaryData, PartLot, Printer, Product, ProductPart, Run } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const A1: Printer = { id: 1, code: 'A1-01', name: 'Bambu A1', model: 'A1', serial_no: '', status: 'free', avg_watts: 100, active: true }
const DINO: Product = { id: 10, sku: 'DINO-01', name: 'Dino', category: 'toy', tracking_level: 'batch', base_price: '0', reorder_level: 0, active: true }
const PARTS: ProductPart[] = [
  { id: 21, product: 10, name: 'Head', qty_per_product: 1, weight_g: '20', active: true, aliases: [] },
  { id: 22, product: 10, name: 'Leg', qty_per_product: 4, weight_g: '5', active: true, aliases: [] },
]
const DONE: Run = {
  id: 31, batch: 9, printer: 1, status: 'qc_done', outcome: 'finished', started_at: '2026-11-29T04:00:00Z',
  ended_at: '2026-11-29T06:00:00Z', job_name: 'dino', job_file: '', objects: [], printer_report: {}, finished_by: 'printer',
  lines: [
    { id: 41, part: 21, part_name: 'Head', implicit: false, object_name: '', qty_printed: 4, qty_skipped: 0, qty_good: 3, qty_rejected: 1 },
    { id: 42, part: 22, part_name: 'Leg', implicit: false, object_name: '', qty_printed: 8, qty_skipped: 0, qty_good: 8, qty_rejected: 0 },
  ],
  usages: [],
}
const SUMMARY: BatchSummaryData = {
  batch: 9, target: 4, complete_products: 2, complete_with_part_stock: 3,
  parts: [
    { part: 21, name: 'Head', qty_per_product: 1, needed: 4, printed: 4, good: 3, rejected: 1, awaiting_qc: 0, in_part_stock: 0, to_print: 1 },
    { part: 22, name: 'Leg', qty_per_product: 4, needed: 16, printed: 8, good: 8, rejected: 0, awaiting_qc: 0, in_part_stock: 4, to_print: 4 },
  ],
}
const COST = {
  filament_cost: '10.00', electricity_cost: '2.00', wear_cost: '1.00', batch_cost: '13.00', cost_per_good_unit: '6.50',
  runs: [], parts: [], waste: '1.50', product_cost: '5.75', waste_per_product: '0.75', complete_products: 2,
}

function batch(over: Partial<Batch> = {}): Batch {
  return {
    id: 9, batch_no: 'MSM-20261129-01', product: 10, qty_planned: 4, qty_good: 0, qty_rejected: 0,
    status: 'in_progress', started_at: null, ended_at: null, lithophane_units: [], assignments: [], runs: [DONE], ...over,
  }
}

function server(me: object, extra: Record<string, unknown> = {}) {
  return mockApi({
    'GET /me/': { body: me },
    'GET /printers/': { body: page([A1]) },
    'GET /products/': { body: page([DINO]) },
    'GET /spools/': { body: page([]) },
    'GET /products/10/parts/': { body: PARTS },
    'GET /batches/9/': { body: batch() },
    'GET /batches/9/summary/': { body: SUMMARY },
    'GET /batches/9/cost/': { body: COST },
    ...(extra as object),
  })
}

describe('batch summary and close', () => {
  it('shows per part what is still to print and the complete products', async () => {
    server(PRODUCTION)
    renderApp('/batches/9', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Parts of this batch' })
    const leg = within(table).getByRole('row', { name: /Leg/ })
    expect(within(leg).getAllByRole('cell').map((c) => c.textContent)).toEqual(['Leg ×4', '16', '8', '8', '0', '0', '4', '4'])
    expect(screen.getByText(/Complete products:/)).toHaveTextContent('Complete products: 2 of 4 (3 with parts stock)')
    // no money for the Production Manager
    expect(screen.queryByText('Waste per product')).not.toBeInTheDocument()
  })

  it('closes the batch after a confirmation and reports what went to stock', async () => {
    const leftover: PartLot = { id: 7, part: 22, part_name: 'Leg', product: 10, sku: 'DINO-01', batch: 9, batch_no: 'MSM-20261129-01', on_hand: 0, created_at: '' }
    const { calls } = server(PRODUCTION, {
      'POST /batches/9/close/': {
        body: {
          batch: batch({ status: 'closed', qty_good: 2 }),
          lot: { id: 3, product: 10, batch: 9, on_hand: 2, reserved: 0, available: 2, location: 'A2', created_at: '' },
          part_lots: [{ ...leftover, part: 21, part_name: 'Head', on_hand: 1 }],
        },
      },
    })
    const { user } = renderApp('/batches/9', { token: 't' })
    const summary = await screen.findByRole('region', { name: 'Summary' })
    await within(summary).findByRole('table', { name: 'Parts of this batch' })
    await user.click(within(summary).getByLabelText('Use parts stock to complete more products'))
    await user.type(within(summary).getByLabelText(/Shelf location/), 'A2')
    await user.click(within(summary).getByRole('button', { name: 'Close batch' }))
    expect(within(summary).getByText(/2 complete products go to stock/)).toBeInTheDocument()
    await user.click(within(summary).getByRole('button', { name: 'Yes, close batch' }))
    expect(await screen.findByText('Batch closed: 2 products added to stock; to parts stock: 1 Head.')).toBeInTheDocument()
    expect(calls.find((c: Call) => c.path === '/batches/9/close/')!.body).toEqual({ use_part_stock: false, location: 'A2' })
  })

  it('shows why the close was refused', async () => {
    server(PRODUCTION, { 'POST /batches/9/close/': apiError(409, 'runs_open', 'A run of this batch still prints or waits for QC') })
    const { user } = renderApp('/batches/9', { token: 't' })
    const summary = await screen.findByRole('region', { name: 'Summary' })
    await within(summary).findByRole('table', { name: 'Parts of this batch' })
    await user.click(within(summary).getByRole('button', { name: 'Close batch' }))
    expect(within(summary).getByText(/3 complete products go to stock/)).toBeInTheDocument()
    await user.click(within(summary).getByRole('button', { name: 'Yes, close batch' }))
    expect(await within(summary).findByText('A run of this batch still prints or waits for QC')).toBeInTheDocument()
  })

  it('offers no close while a run waits for QC', async () => {
    server(PRODUCTION, { 'GET /batches/9/': { body: batch({ runs: [DONE, { ...DONE, id: 32, status: 'printed' }] }) } })
    renderApp('/batches/9', { token: 't' })
    expect(await screen.findByText('The batch can close once every run is finished and QC’d.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close batch' })).not.toBeInTheDocument()
  })

  it('shows a refused shelf location on its field', async () => {
    server(PRODUCTION, { 'POST /batches/9/close/': apiError(400, 'validation_error', 'Some inputs are not valid', { location: ['Too long.'] }) })
    const { user } = renderApp('/batches/9', { token: 't' })
    const summary = await screen.findByRole('region', { name: 'Summary' })
    await within(summary).findByRole('table', { name: 'Parts of this batch' })
    await user.click(within(summary).getByRole('button', { name: 'Close batch' }))
    await user.click(within(summary).getByRole('button', { name: 'Yes, close batch' }))
    expect(await within(summary).findByText('Too long.')).toBeInTheDocument()
  })

  it('shows the Owner the waste and the cost per product', async () => {
    server(OWNER)
    renderApp('/batches/9', { token: 't' })
    expect(await screen.findByText('Waste per product')).toBeInTheDocument()
    expect(screen.getByText('Product cost')).toBeInTheDocument()
  })

  it('closes a lithophane batch printed in runs with its unit QC', async () => {
    const unit = { id: 21, unit_code: 'LP-0001', order: 5, order_no: 'MST-10003', product: 10, status: 'printing', size: '', approved_at: null, batch: 9 }
    server(PRODUCTION, {
      'GET /batches/9/': { body: batch({ lithophane_units: ['LP-0001'], qty_planned: 1, runs: [{ ...DONE, status: 'printed', lines: [] }] }) },
      'GET /lithophane/': { body: page([unit]) },
    })
    renderApp('/batches/9', { token: 't' })
    expect(await screen.findByRole('checkbox', { name: /LP-0001/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Close batch' })).not.toBeInTheDocument()
  })

  it('hides the close without the QC permission', async () => {
    server({ ...PRODUCTION, permissions: PRODUCTION.permissions.filter((p) => p !== 'production.qc_printbatch') })
    renderApp('/batches/9', { token: 't' })
    await screen.findByRole('table', { name: 'Parts of this batch' })
    expect(screen.queryByRole('button', { name: 'Close batch' })).not.toBeInTheDocument()
  })
})
