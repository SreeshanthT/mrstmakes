import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Batch, LithophaneUnit, Printer, Product, Spool } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

const STARTED = '2026-01-10T04:30:00Z' // safely in the past for the end-time checks
const ENDED = '2026-01-10T06:30:00Z'
const PRINTER: Printer = { id: 1, code: 'A1-01', name: 'Bambu Lab A1', model: 'A1', serial_no: '', status: 'free', avg_watts: 100, active: true }
const DINO: Product = { id: 10, sku: 'DSK-001', name: 'Desk dino', category: 'decor', tracking_level: 'batch', base_price: '149.00', reorder_level: 12, active: true }
const LITHO: Product = { ...DINO, id: 11, sku: 'LTH-A5', name: 'Lithophane A5', category: 'lithophane', tracking_level: 'unit' }
const SPOOLS: Spool[] = [
  { id: 1, material: 'PLA', colour: 'white', brand: 'Bambu', grams_initial: '1000.00', grams_left: '910.00', cost_per_kg: '900.00', opened_at: null },
  { id: 2, material: 'PLA', colour: 'black', brand: 'Bambu', grams_initial: '1000.00', grams_left: '60.00', cost_per_kg: '900.00', opened_at: null },
  { id: 3, material: 'PLA', colour: 'red', brand: 'Bambu', grams_initial: '1000.00', grams_left: '0.00', cost_per_kg: '900.00', opened_at: null },
]

function makeBatch(over: Partial<Batch> = {}): Batch {
  return {
    id: 7, batch_no: 'MSM-20261125-P1-02', printer: 1, product: 10, qty_planned: 10, qty_good: 0, qty_rejected: 0,
    status: 'planned', started_at: null, ended_at: null, lithophane_units: [], ...over,
  }
}

/** A fake server holding one batch that the actions move along. */
function server(me: object, start: Batch, extra: Record<string, unknown> = {}) {
  let current = start
  const answer = (next: Partial<Batch>) => {
    current = { ...current, ...next }
    return { body: current }
  }
  const api = mockApi({
    'GET /me/': { body: me },
    'GET /printers/': { body: page([PRINTER]) },
    'GET /products/': { body: page([DINO, LITHO]) },
    'GET /spools/': { body: page(SPOOLS) },
    'GET /batches/7/': () => ({ body: current }),
    'POST /batches/7/start/': () => answer({ status: 'printing', started_at: STARTED }),
    'POST /batches/7/finish/': (call: Call) =>
      answer({ status: 'printed', ended_at: (call.body as { ended_at: string }).ended_at }),
    'POST /batches/7/cancel/': () => answer({ status: 'cancelled' }),
    'GET /batches/7/cost/': {
      body: { filament_cost: '81.00', electricity_cost: '1.60', wear_cost: '12.00', batch_cost: '94.60', cost_per_good_unit: null },
    },
    ...(extra as object),
  })
  return { ...api, current: () => current }
}

const posts = (calls: Call[]) => calls.filter((c) => c.method === 'POST')

describe('batch detail', () => {
  it('starts a planned batch', async () => {
    const { calls } = server(PRODUCTION, makeBatch())
    const { user } = renderApp('/batches/7', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'MSM-20261125-P1-02' })).toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Batch progress' })).getByText('Planned')).toHaveAttribute('aria-current', 'step')
    expect(screen.queryByRole('region', { name: 'Finish printing' })).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Start printing' }))
    expect(await screen.findByRole('region', { name: 'Finish printing' })).toBeInTheDocument()
    expect(screen.getByText('Printing started.')).toBeInTheDocument()
    expect(posts(calls).map((c) => c.path)).toEqual(['/batches/7/start/'])
  })

  it('hides the actions from a user who may only look at batches', async () => {
    const viewer = { id: 9, username: 'viewer', role: 'Viewer', permissions: ['production.view_printbatch', 'catalog.view_product', 'catalog.view_printer'] }
    server(viewer, makeBatch())
    renderApp('/batches/7', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'MSM-20261125-P1-02' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Start printing' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /cancel/i })).not.toBeInTheDocument()
  })

  it('shows printer_not_free from Start in a banner', async () => {
    server(OWNER, makeBatch(), {
      'POST /batches/7/start/': apiError(409, 'printer_not_free', 'Printer A1-01 is busy'),
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Start printing' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Printer A1-01 is busy')
  })

  it('finishes with spool rows and checks them first', async () => {
    const { calls } = server(PRODUCTION, makeBatch({ status: 'printing', started_at: STARTED }))
    const { user } = renderApp('/batches/7', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Finish printing' })
    const spool1 = await within(form).findByLabelText('Spool 1')
    expect(within(spool1).queryByText(/red/)).not.toBeInTheDocument() // empty spools are not offered

    await user.click(within(form).getByRole('button', { name: 'Finish printing' }))
    expect(within(form).getByLabelText('Spool 1')).toHaveAccessibleDescription('Choose a spool.')
    expect(within(form).getByLabelText('Grams used, spool 1')).toHaveAccessibleDescription(/more than 0/)
    await user.selectOptions(spool1, '1')
    await user.type(within(form).getByLabelText('Grams used, spool 1'), '0')
    await user.click(within(form).getByRole('button', { name: 'Finish printing' }))
    expect(within(form).getByLabelText('Grams used, spool 1')).toHaveAccessibleDescription(/more than 0/)
    expect(within(form).getByLabelText('Spool 1')).not.toHaveAttribute('aria-invalid')
    expect(posts(calls)).toHaveLength(0)

    await user.clear(within(form).getByLabelText('Grams used, spool 1'))
    await user.type(within(form).getByLabelText('Grams used, spool 1'), '85.5')
    await user.click(within(form).getByRole('button', { name: 'Add another spool' }))
    await user.selectOptions(within(form).getByLabelText('Spool 2'), '2')
    await user.type(within(form).getByLabelText('Grams used, spool 2'), '4.5')
    await user.click(within(form).getByRole('button', { name: 'Finish printing' }))

    expect(await screen.findByRole('region', { name: 'Quality check' })).toBeInTheDocument()
    const body = posts(calls)[0].body as { ended_at: string; spools: unknown[] }
    expect(body.spools).toEqual([
      { spool_id: 1, grams_used: '85.5' },
      { spool_id: 2, grams_used: '4.5' },
    ])
    expect(new Date(body.ended_at).toISOString()).toBe(body.ended_at) // sent as ISO with offset
    // untouched, the end time is the moment Finish was pressed, not when the form opened
    expect(Math.abs(new Date(body.ended_at).getTime() - Date.now())).toBeLessThan(60_000)
  })

  it('refuses a spool listed twice and an end time before the start', async () => {
    const { calls } = server(OWNER, makeBatch({ status: 'printing', started_at: STARTED }))
    const { user } = renderApp('/batches/7', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Finish printing' })
    await user.selectOptions(await within(form).findByLabelText('Spool 1'), '1')
    await user.type(within(form).getByLabelText('Grams used, spool 1'), '10')
    await user.click(within(form).getByRole('button', { name: 'Add another spool' }))
    await user.selectOptions(within(form).getByLabelText('Spool 2'), '1')
    await user.type(within(form).getByLabelText('Grams used, spool 2'), '5')
    const ended = within(form).getByLabelText('Ended at')
    await user.clear(ended)
    await user.type(ended, '2026-01-09T10:00')
    await user.click(within(form).getByRole('button', { name: 'Finish printing' }))
    expect(within(form).getByLabelText('Spool 2')).toHaveAccessibleDescription('This spool is listed twice.')
    expect(within(form).getByLabelText('Ended at')).toHaveAccessibleDescription(/before the start time/)
    expect(posts(calls)).toHaveLength(0)
  })

  it('shows a server error that belongs to no field in the banner', async () => {
    server(OWNER, makeBatch({ status: 'printing', started_at: STARTED }), {
      'POST /batches/7/finish/': apiError(409, 'wrong_status', 'Batch is printed, expected printing'),
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Finish printing' })
    await user.selectOptions(await within(form).findByLabelText('Spool 1'), '1')
    await user.type(within(form).getByLabelText('Grams used, spool 1'), '10')
    await user.click(within(form).getByRole('button', { name: 'Finish printing' }))
    expect(await within(form).findByRole('alert')).toHaveTextContent('Batch is printed, expected printing')
  })

  it('shows spool_too_low on the row of that spool', async () => {
    server(OWNER, makeBatch({ status: 'printing', started_at: STARTED }), {
      'POST /batches/7/finish/': apiError(409, 'spool_too_low', 'Spool #2 has only 60.00 g left', { spool_id: 2 }),
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Finish printing' })
    await user.selectOptions(await within(form).findByLabelText('Spool 1'), '2')
    await user.type(within(form).getByLabelText('Grams used, spool 1'), '90')
    await user.click(within(form).getByRole('button', { name: 'Finish printing' }))
    expect(await within(form).findByText('Spool #2 has only 60.00 g left')).toBeInTheDocument()
    expect(within(form).getByLabelText('Spool 1')).toHaveAttribute('aria-invalid', 'true')
    expect(within(form).queryByRole('alert')).not.toBeInTheDocument()
  })

  it('checks the QC counts against the plate and shows the new stock lot', async () => {
    const { calls } = server(PRODUCTION, makeBatch({ status: 'printed', started_at: STARTED, ended_at: ENDED }), {
      'POST /batches/7/qc/': (call: Call) => {
        const { qty_good, qty_rejected } = call.body as { qty_good: number; qty_rejected: number }
        return {
          body: {
            batch: makeBatch({ status: 'qc_done', qty_good, qty_rejected }),
            lot: { id: 4, product: 10, batch: 7, on_hand: qty_good, reserved: 0, available: qty_good, location: 'Shelf A2', unit_cost: '10.51', created_at: '2026-11-25T06:40:00Z' },
          },
        }
      },
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Quality check' })
    const good = within(form).getByLabelText('Good units')
    await user.clear(good)
    await user.type(good, '8')
    await user.click(within(form).getByRole('button', { name: 'Save QC' }))
    expect(within(form).getByRole('alert')).toHaveTextContent('must be 10')
    expect(posts(calls)).toHaveLength(0)

    const rejected = within(form).getByLabelText('Rejected units')
    await user.clear(rejected)
    await user.type(rejected, '2')
    await user.type(within(form).getByLabelText('Shelf location'), 'Shelf A2')
    await user.click(within(form).getByRole('button', { name: 'Save QC' }))
    expect(await screen.findByText('QC saved: 8 good, 2 rejected. 8 units added to stock at Shelf A2.')).toBeInTheDocument()
    expect(screen.queryByText(/₹10.51/)).not.toBeInTheDocument() // Production sees no cost
    expect(posts(calls)[0].body).toEqual({ qty_good: 8, qty_rejected: 2, location: 'Shelf A2' })
  })

  it('tells the Owner the unit cost of the new lot', async () => {
    server(OWNER, makeBatch({ status: 'printed', started_at: STARTED, ended_at: ENDED }), {
      'POST /batches/7/qc/': {
        body: {
          batch: makeBatch({ status: 'qc_done', qty_good: 10, qty_rejected: 0 }),
          lot: { id: 4, product: 10, batch: 7, on_hand: 10, reserved: 0, available: 10, location: '', unit_cost: '9.46', created_at: ENDED },
        },
      },
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Quality check' })
    await user.click(within(form).getByRole('button', { name: 'Save QC' }))
    expect(await screen.findByText('QC saved: 10 good, 0 rejected. 10 units added to stock, ₹9.46 each.')).toBeInTheDocument()
  })

  it('explains when the lithophane units cannot be loaded', async () => {
    let up = false
    const printed = makeBatch({ product: 11, qty_planned: 1, status: 'printed', lithophane_units: ['LP-0001'] })
    server(PRODUCTION, printed, {
      'GET /lithophane/': () =>
        up
          ? { body: page([{ id: 21, unit_code: 'LP-0001', order: 5, order_no: 'MST-10003', product: 11, status: 'printing', size: '', approved_at: null, batch: 7 }]) }
          : apiError(503, 'error', 'Service unavailable'),
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    expect(await screen.findByRole('alert')).toHaveTextContent('Service unavailable')
    expect(screen.queryByText(/All 0 pass/)).not.toBeInTheDocument()
    up = true
    await user.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('checkbox', { name: /LP-0001/ })).toBeInTheDocument()
  })

  it('keeps the new status when the reload after an action fails', async () => {
    let reads = 0
    server(PRODUCTION, makeBatch(), {
      'GET /batches/7/': () => {
        reads += 1
        return reads === 1 ? { body: makeBatch() } : apiError(503, 'error', 'Service unavailable')
      },
      'POST /batches/7/start/': { body: makeBatch({ status: 'printing', started_at: STARTED }) },
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Start printing' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Service unavailable')
    expect(screen.getByRole('region', { name: 'Finish printing' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Start printing' })).not.toBeInTheDocument()
  })

  it('sends the failed lithophane units by id', async () => {
    const units: LithophaneUnit[] = [
      { id: 21, unit_code: 'LP-0001', order: 5, order_no: 'MST-10003', product: 11, status: 'printing', size: 'A5', approved_at: null, batch: 7 },
      { id: 22, unit_code: 'LP-0002', order: 5, order_no: 'MST-10003', product: 11, status: 'printing', size: 'A5', approved_at: null, batch: 7 },
    ]
    const printed = makeBatch({ product: 11, qty_planned: 2, status: 'printed', lithophane_units: ['LP-0001', 'LP-0002'] })
    const { calls } = server(OWNER, printed, {
      'GET /lithophane/': { body: page(units) },
      'POST /batches/7/qc/': { body: { batch: { ...printed, status: 'qc_done', qty_good: 1, qty_rejected: 1 }, lot: null } },
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    const form = await screen.findByRole('region', { name: 'Quality check' })
    await user.click(await within(form).findByRole('checkbox', { name: /LP-0002/ }))
    expect(within(form).getByText('1 pass, 1 go back for a reprint.')).toBeInTheDocument()
    await user.click(within(form).getByRole('button', { name: 'Save QC' }))
    expect(await screen.findByText('QC saved: 1 good, 1 rejected.')).toBeInTheDocument()
    expect(calls.find((c) => c.path === '/lithophane/')!.query.get('batch')).toBe('7')
    expect(posts(calls)[0].body).toEqual({ rejected_units: [22] })
  })

  it('asks before cancelling', async () => {
    const { calls } = server(PRODUCTION, makeBatch({ status: 'printing', started_at: STARTED }))
    const { user } = renderApp('/batches/7', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Cancel batch' }))
    const confirm = screen.getByRole('group', { name: 'Confirm cancel' })
    expect(confirm).toHaveTextContent('The printer is freed.')
    await user.click(within(confirm).getByRole('button', { name: 'Keep it' }))
    expect(posts(calls)).toHaveLength(0)
    await user.click(screen.getByRole('button', { name: 'Cancel batch' }))
    await user.click(screen.getByRole('button', { name: 'Yes, cancel the batch' }))
    expect(await screen.findByText('This batch was cancelled.')).toBeInTheDocument()
    expect(screen.getAllByRole('status')).toHaveLength(1) // announced once
    expect(screen.queryByRole('button', { name: 'Cancel batch' })).not.toBeInTheDocument()
    expect(posts(calls).map((c) => c.path)).toEqual(['/batches/7/cancel/'])
  })

  it('shows the Owner the cost and never asks for it as Production', async () => {
    const printing = makeBatch({ status: 'printed', started_at: STARTED, ended_at: ENDED })
    server(OWNER, printing)
    const { unmount } = renderApp('/batches/7', { token: 't' })
    const cost = await screen.findByRole('region', { name: 'Cost' })
    expect(await within(cost).findByText('₹12.00')).toBeInTheDocument()
    expect(within(cost).getByText('₹94.60')).toBeInTheDocument()
    unmount()

    const { calls } = server(PRODUCTION, printing)
    renderApp('/batches/7', { token: 't' })
    await screen.findByRole('region', { name: 'Quality check' })
    expect(screen.queryByRole('region', { name: 'Cost' })).not.toBeInTheDocument()
    expect(calls.some((c) => c.path === '/batches/7/cost/')).toBe(false)
  })

  it('shows only the action of each status', async () => {
    for (const [status, present, absent] of [
      ['printing', 'Finish printing', /Start printing|Save QC/],
      ['printed', 'Save QC', /Start printing|Finish printing|Cancel batch/],
    ] as const) {
      server(PRODUCTION, makeBatch({ status, started_at: STARTED, ended_at: status === 'printed' ? ENDED : null }))
      const { unmount } = renderApp('/batches/7', { token: 't' })
      expect(await screen.findByRole('button', { name: present })).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: absent })).not.toBeInTheDocument()
      unmount()
    }
  })

  it('shows no actions for a finished batch', async () => {
    server(PRODUCTION, makeBatch({ status: 'qc_done', qty_good: 9, qty_rejected: 1 }))
    renderApp('/batches/7', { token: 't' })
    expect(await screen.findByText('9 / 1')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Start|Finish|Save QC|Cancel batch/ })).not.toBeInTheDocument()
  })
})
