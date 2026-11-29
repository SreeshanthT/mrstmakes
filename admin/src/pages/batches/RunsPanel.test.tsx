import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Batch, Printer, Product, ProductPart, Run, Spool } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, PRODUCTION_PERMS, renderApp } from '../../test/render'

const A1: Printer = { id: 1, code: 'A1-01', name: 'Bambu A1', model: 'A1', serial_no: '', status: 'free', avg_watts: 100, active: true }
const A2: Printer = { ...A1, id: 2, code: 'A1-02' }
const DINO: Product = { id: 10, sku: 'DINO-01', name: 'Dino', category: 'toy', tracking_level: 'batch', base_price: '0', reorder_level: 0, active: true }
const KEY: Product = { ...DINO, id: 11, sku: 'KEY-01', name: 'Keychain' }
const SPOOL: Spool = { id: 5, material: 'PLA', colour: 'white', brand: '', grams_initial: '1000', grams_left: '900', opened_at: null }
const PARTS: ProductPart[] = [
  { id: 21, product: 10, name: 'Head', qty_per_product: 1, weight_g: '20', active: true, aliases: [] },
  { id: 22, product: 10, name: 'Leg', qty_per_product: 4, weight_g: '5', active: true, aliases: [] },
]
const PRINTED: Run = {
  id: 31, batch: 9, printer: 1, status: 'printed', outcome: 'finished', started_at: '2026-11-29T04:00:00Z',
  ended_at: '2026-11-29T06:00:00Z', job_name: 'dino plate', job_file: '', objects: [], printer_report: {}, finished_by: 'printer',
  lines: [
    { id: 41, part: 21, part_name: 'Head', implicit: false, object_name: '', qty_printed: 4, qty_skipped: 0, qty_good: 0, qty_rejected: 0, cost: '37.07' },
    { id: 42, part: 22, part_name: 'Leg', implicit: false, object_name: '', qty_printed: 8, qty_skipped: 1, qty_good: 0, qty_rejected: 0, cost: '18.53' },
  ],
  usages: [{ spool: 5, grams_used: '60.00' }], filament_cost: '54.00', electricity_cost: '1.60', wear_cost: '0.00',
}
const PRINTING: Run = { ...PRINTED, id: 32, printer: 2, status: 'printing', outcome: '', ended_at: null, job_name: '', lines: [], usages: [] }

function batch(over: Partial<Batch> = {}): Batch {
  return {
    id: 9, batch_no: 'MSM-20261129-01', printer: null, product: 10, qty_planned: 10, qty_good: 0, qty_rejected: 0,
    status: 'in_progress', started_at: null, ended_at: null, lithophane_units: [],
    assignments: [{ printer: 1, printer_code: 'A1-01', slot_spools: {}, assigned_at: '' }, { printer: 2, printer_code: 'A1-02', slot_spools: {}, assigned_at: '' }],
    runs: [PRINTED, PRINTING], ...over,
  }
}

function server(me: object, start: Batch, extra: Record<string, unknown> = {}) {
  let current = start
  const api = mockApi({
    'GET /me/': { body: me },
    'GET /printers/': { body: page([A1, A2]) },
    'GET /products/': { body: page([DINO, KEY]) },
    'GET /spools/': { body: page([SPOOL]) },
    'GET /products/10/parts/': { body: PARTS },
    'GET /products/11/parts/': { body: [] },
    'GET /batches/9/': () => ({ body: current }),
    ...(extra as object),
  })
  return { ...api, set: (b: Batch) => (current = b) }
}

describe('runs on the batch page', () => {
  it('lists the runs with their pieces, filament and costs', async () => {
    server(OWNER, batch())
    renderApp('/batches/9', { token: 't' })
    const run = await screen.findByRole('listitem', { name: 'Run 31' })
    expect(within(run).getByText('A1-01')).toBeInTheDocument()
    expect(within(run).getByText('Filament: spool #5 60 g')).toBeInTheDocument()
    const leg = within(within(run).getByRole('table', { name: 'Pieces of run 31' })).getByText('Leg').closest('tr')!
    expect(within(leg).getAllByRole('cell').map((c) => c.textContent)).toEqual(['Leg', '8', '1', '—', '—', '₹18.53'])
    expect(within(run).getByText(/Cost: filament ₹54.00/)).toBeInTheDocument()
  })

  it('hides costs without view_costs', async () => {
    server(PRODUCTION, batch({ runs: [{ ...PRINTED, filament_cost: undefined, electricity_cost: undefined, wear_cost: undefined,
      lines: PRINTED.lines.map((l) => ({ ...l, cost: undefined })) }] }))
    renderApp('/batches/9', { token: 't' })
    const run = await screen.findByRole('listitem', { name: 'Run 31' })
    expect(within(run).queryByText(/Cost:/)).not.toBeInTheDocument()
    expect(within(run).queryByRole('columnheader', { name: 'Cost' })).not.toBeInTheDocument()
  })

  it('starts a print and finishes it with part lines', async () => {
    const { calls, set } = server(PRODUCTION, batch({ runs: [PRINTING] }), {
      'POST /batches/9/runs/': { status: 201, body: PRINTING },
      'POST /runs/32/finish/': { body: PRINTED },
    })
    const { user } = renderApp('/batches/9', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Start a print on A1-01' }))
    expect(await screen.findByText('A print started on A1-01.')).toBeInTheDocument()
    const run = screen.getByRole('listitem', { name: 'Run 32' })
    await user.click(within(run).getByRole('button', { name: 'Finish run 32' }))
    const form = within(run).getByRole('form', { name: 'Finish run 32' })
    await user.selectOptions(await within(form).findByLabelText('Spool 1'), '5')
    await user.type(within(form).getByLabelText('Grams used, spool 1'), '60')
    await user.type(await within(form).findByLabelText('Head pieces'), '4')
    await user.type(within(form).getByLabelText('Leg pieces'), '8')
    set(batch({ runs: [{ ...PRINTED, id: 32, printer: 2 }] }))
    await user.click(within(form).getByRole('button', { name: 'Finish run' }))
    expect(await screen.findByText('Run finished. Next: QC.')).toBeInTheDocument()
    const body = calls.find((c) => c.path === '/runs/32/finish/')!.body as Record<string, unknown>
    expect(Number.isNaN(Date.parse(body.ended_at as string))).toBe(false)
    expect(body).toMatchObject({ outcome: 'finished', spools: [{ spool_id: 5, grams_used: '60' }],
      lines: [{ part: 21, qty_printed: 4 }, { part: 22, qty_printed: 8 }] })
    expect(calls.some((c: Call) => c.path === '/batches/9/runs/' && (c.body as { printer: number }).printer === 1)).toBe(true)
  })

  it('finishes a product without parts with a quantity and shows an API error', async () => {
    server(PRODUCTION, batch({ product: 11, runs: [PRINTING] }), {
      'POST /runs/32/finish/': apiError(409, 'spool_too_low', 'Spool #5 has only 900 g left', { spool_id: 5 }),
      'POST /runs/32/cancel/': { body: { ...PRINTING, status: 'cancelled' } },
    })
    const { user } = renderApp('/batches/9', { token: 't' })
    const run = await screen.findByRole('listitem', { name: 'Run 32' })
    await user.click(within(run).getByRole('button', { name: 'Finish run 32' }))
    const form = within(run).getByRole('form', { name: 'Finish run 32' })
    await user.selectOptions(await within(form).findByLabelText('Spool 1'), '5')
    await user.type(within(form).getByLabelText('Grams used, spool 1'), '950')
    await user.type(await within(form).findByLabelText('Pieces'), '20')
    await user.click(within(form).getByRole('button', { name: 'Finish run' }))
    expect(await within(form).findByText('Spool #5 has only 900 g left')).toBeInTheDocument()
    await user.click(within(form).getByRole('button', { name: 'Close' }))
    await user.click(within(run).getByRole('button', { name: 'Cancel run 32' }))
    await user.click(within(run).getByRole('button', { name: 'Yes, cancel run 32' }))
    expect(await screen.findByText('Run cancelled.')).toBeInTheDocument()
  })

  it('checks the end time and the pieces before sending', async () => {
    const { calls } = server(PRODUCTION, batch({ runs: [PRINTING] }))
    const { user } = renderApp('/batches/9', { token: 't' })
    const run = await screen.findByRole('listitem', { name: 'Run 32' })
    await user.click(within(run).getByRole('button', { name: 'Finish run 32' }))
    const form = within(run).getByRole('form', { name: 'Finish run 32' })
    await user.clear(within(form).getByLabelText('Ended at'))
    expect(within(form).getByText('Enter the end time.')).toBeInTheDocument()
    await user.type(await within(form).findByLabelText('Head pieces'), '4.5')
    expect(within(form).getByText('Pieces are whole numbers (0 or more).')).toBeInTheDocument()
    expect(within(form).getByRole('button', { name: 'Finish run' })).toBeDisabled()
    expect(calls.some((c) => c.path === '/runs/32/finish/')).toBe(false)
  })

  it('offers no actions without run_printbatch', async () => {
    server({ ...PRODUCTION, permissions: PRODUCTION_PERMS.filter((p) => p !== 'production.run_printbatch') }, batch())
    renderApp('/batches/9', { token: 't' })
    const run = await screen.findByRole('listitem', { name: 'Run 32' })
    expect(within(run).queryByRole('button', { name: /Finish run/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Start a print/ })).not.toBeInTheDocument()
  })
})
