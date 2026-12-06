import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Batch, LithophaneUnit, Printer, Product, Run } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const STARTED = '2026-01-10T04:30:00Z'
const ENDED = '2026-01-10T06:30:00Z'
const PRINTER: Printer = { id: 1, code: 'A1-01', name: 'Bambu Lab A1', model: 'A1', serial_no: '', status: 'free', avg_watts: 100, active: true }
const DINO: Product = { id: 10, sku: 'DSK-001', name: 'Desk dino', category: 'decor', tracking_level: 'batch', base_price: '149.00', reorder_level: 12, active: true }
const LITHO: Product = { ...DINO, id: 11, sku: 'LTH-A5', name: 'Lithophane A5', category: 'lithophane', tracking_level: 'unit' }
const PRINTED_RUN: Run = {
  id: 31, batch: 7, printer: 1, status: 'printed', outcome: 'finished', started_at: STARTED, ended_at: ENDED,
  job_name: '', job_file: '', objects: [], printer_report: {}, finished_by: 'manual',
  lines: [{ id: 41, part: null, part_name: null, implicit: true, object_name: '', qty_printed: 2, qty_skipped: 0, qty_good: 0, qty_rejected: 0 }],
  usages: [],
}

function makeBatch(over: Partial<Batch> = {}): Batch {
  return {
    id: 7, batch_no: 'MSM-20261125-02', product: 10, qty_planned: 10, qty_good: 0, qty_rejected: 0,
    status: 'planned', started_at: null, ended_at: null, lithophane_units: [], assignments: [], runs: [], ...over,
  }
}

const SUMMARY = {
  batch: 7, target: 10, complete_products: 0, complete_with_part_stock: 0,
  parts: [{ part: null, name: 'Desk dino', qty_per_product: 1, needed: 10, printed: 0, good: 0, rejected: 0, awaiting_qc: 0, in_part_stock: 0, to_print: 10 }],
}

/** A fake server holding one batch that the actions move along. */
function server(me: object, start: Batch, extra: Record<string, unknown> = {}) {
  let current = start
  const api = mockApi({
    'GET /me/': { body: me },
    'GET /printers/': { body: page([PRINTER]) },
    'GET /products/': { body: page([DINO, LITHO]) },
    'GET /spools/': { body: page([]) },
    'GET /products/10/parts/': { body: [] },
    'GET /batches/7/': () => ({ body: current }),
    'GET /batches/7/summary/': { body: SUMMARY },
    'POST /batches/7/cancel/': () => {
      current = { ...current, status: 'cancelled', assignments: [] }
      return { body: current }
    },
    'GET /batches/7/cost/': {
      body: { filament_cost: '81.00', electricity_cost: '1.60', wear_cost: '12.00', batch_cost: '94.60', cost_per_good_unit: null, runs: [], parts: [] },
    },
    ...(extra as object),
  })
  return { ...api, current: () => current }
}

const posts = (calls: Call[]) => calls.filter((c) => c.method === 'POST')

const UNITS: LithophaneUnit[] = [
  { id: 21, unit_code: 'LP-0001', order: 5, order_no: 'MST-10003', product: 11, status: 'printing', size: 'A5', approved_at: null, batch: 7 },
  { id: 22, unit_code: 'LP-0002', order: 5, order_no: 'MST-10003', product: 11, status: 'printing', size: 'A5', approved_at: null, batch: 7 },
]
const LITHO_BATCH = makeBatch({ product: 11, qty_planned: 2, status: 'in_progress', lithophane_units: ['LP-0001', 'LP-0002'], runs: [PRINTED_RUN] })

describe('batch detail', () => {
  it('shows a planned batch with its printers and the step it is at', async () => {
    server(PRODUCTION, makeBatch({ assignments: [{ printer: 1, printer_code: 'A1-01', slot_spools: {}, assigned_at: STARTED }] }))
    renderApp('/batches/7', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'MSM-20261125-02' })).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Batch progress' })).getByText('Planned')).toHaveAttribute('aria-current', 'step')
    expect(screen.getByText('Printers', { selector: 'dt' }).nextSibling).toHaveTextContent('A1-01')
    expect(screen.queryByRole('region', { name: 'Summary' })).not.toBeInTheDocument()
  })

  it('hides the actions from a user who may only look at batches', async () => {
    const viewer = { id: 9, username: 'viewer', role: 'Viewer', permissions: ['production.view_printbatch', 'catalog.view_product', 'catalog.view_printer'] }
    server(viewer, makeBatch())
    renderApp('/batches/7', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'MSM-20261125-02' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /cancel/i })).not.toBeInTheDocument()
  })

  it('explains when the lithophane units cannot be loaded', async () => {
    let up = false
    server(PRODUCTION, LITHO_BATCH, {
      'GET /lithophane/': () => (up ? { body: page(UNITS) } : apiError(503, 'error', 'Service unavailable')),
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    expect(await screen.findByText('Service unavailable')).toBeInTheDocument()
    up = true
    await user.click(screen.getAllByRole('button', { name: 'Try again' }).at(-1)!)
    expect(await screen.findByRole('checkbox', { name: /LP-0001/ })).toBeInTheDocument()
  })

  it('sends the failed lithophane units by id and closes the batch', async () => {
    const { calls } = server(OWNER, LITHO_BATCH, {
      'GET /lithophane/': { body: page(UNITS) },
      'POST /batches/7/qc/': { body: { batch: { ...LITHO_BATCH, status: 'closed', qty_good: 1, qty_rejected: 1 }, lot: null } },
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Quality check' })
    await user.click(await within(form).findByRole('checkbox', { name: /LP-0002/ }))
    expect(within(form).getByText('1 pass, 1 go back for a reprint.')).toBeInTheDocument()
    await user.click(within(form).getByRole('button', { name: 'Save QC' }))
    expect(await screen.findByText('Batch closed. QC saved: 1 good, 1 rejected.')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/lithophane/')!.query.get('batch')).toBe('7')
    expect(posts(calls)[0].body).toEqual({ rejected_units: [22] })
  })

  it('offers no unit QC while a run of the lithophane batch still prints', async () => {
    server(PRODUCTION, { ...LITHO_BATCH, runs: [PRINTED_RUN, { ...PRINTED_RUN, id: 32, status: 'printing', outcome: '', ended_at: null }] }, {
      'GET /lithophane/': { body: page(UNITS) },
    })
    renderApp('/batches/7', { token: 't' })
    await screen.findByRole('heading', { name: 'MSM-20261125-02' })
    expect(screen.queryByRole('region', { name: 'Quality check' })).not.toBeInTheDocument()
  })

  it('asks before cancelling', async () => {
    const { calls } = server(PRODUCTION, makeBatch({ assignments: [{ printer: 1, printer_code: 'A1-01', slot_spools: {}, assigned_at: STARTED }] }))
    const { user } = renderApp('/batches/7', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Cancel batch' }))
    const confirm = screen.getByRole('group', { name: 'Confirm cancel' })
    expect(confirm).toHaveTextContent('Its printers are unassigned.')
    await user.click(within(confirm).getByRole('button', { name: 'Keep it' }))
    expect(posts(calls)).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Cancel batch' }))
    await user.click(screen.getByRole('button', { name: 'Yes, cancel the batch' }))
    expect(await screen.findByText('This batch was cancelled.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel batch' })).not.toBeInTheDocument()
    expect(posts(calls).map((c) => c.path)).toEqual(['/batches/7/cancel/'])
  })

  it('keeps the new status when the reload after an action fails', async () => {
    let reads = 0
    server(PRODUCTION, makeBatch(), {
      'GET /batches/7/': () => {
        reads += 1
        return reads === 1 ? { body: makeBatch() } : apiError(503, 'error', 'Service unavailable')
      },
      'POST /batches/7/cancel/': { body: makeBatch({ status: 'cancelled' }) },
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Cancel batch' }))
    await user.click(screen.getByRole('button', { name: 'Yes, cancel the batch' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Service unavailable')
    expect(screen.getByText('This batch was cancelled.')).toBeInTheDocument()
  })

  it('shows the Owner the cost and never asks for it as Production', async () => {
    const printing = makeBatch({ status: 'in_progress', runs: [PRINTED_RUN] })
    server(OWNER, printing)
    const { unmount } = renderApp('/batches/7', { token: 't' })
    const cost = await screen.findByRole('region', { name: 'Cost' })
    expect(await within(cost).findByText('₹12.00')).toBeInTheDocument()
    expect(within(cost).getByText('₹94.60')).toBeInTheDocument()
    unmount()

    const { calls } = server(PRODUCTION, printing)
    renderApp('/batches/7', { token: 't' })
    await screen.findByRole('region', { name: 'Summary' })
    expect(screen.queryByRole('region', { name: 'Cost' })).not.toBeInTheDocument()
    expect(calls.some((c) => c.path === '/batches/7/cost/')).toBe(false)
  })

  it('shows no actions for a closed batch', async () => {
    server(PRODUCTION, makeBatch({ status: 'closed', qty_good: 9, qty_rejected: 1, runs: [{ ...PRINTED_RUN, status: 'qc_done' }] }))
    renderApp('/batches/7', { token: 't' })
    expect(await screen.findByText('9 / 1')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Close batch|Save QC|Cancel batch|Assign/ })).not.toBeInTheDocument()
  })
})
