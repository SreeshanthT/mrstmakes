import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Batch, Printer, Product, ProductPart, Run, Spool } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { PRODUCTION, PRODUCTION_PERMS, renderApp } from '../../test/render'

const A1: Printer = { id: 1, code: 'A1-01', name: 'Bambu A1', model: 'A1', serial_no: '', status: 'free', avg_watts: 100, active: true }
const DINO: Product = { id: 10, sku: 'DINO-01', name: 'Dino', category: 'toy', tracking_level: 'batch', base_price: '0', reorder_level: 0, active: true }
const SPOOL: Spool = { id: 5, material: 'PLA', colour: 'white', brand: '', grams_initial: '1000', grams_left: '900', opened_at: null }
const PARTS: ProductPart[] = [
  { id: 21, product: 10, name: 'Head', qty_per_product: 1, weight_g: '20', active: true, aliases: [] },
  { id: 22, product: 10, name: 'Leg', qty_per_product: 4, weight_g: '5', active: true, aliases: [] },
]
const BASE: Run = {
  id: 31, batch: 9, printer: 1, status: 'printed', outcome: 'finished', started_at: '2026-11-29T04:00:00Z',
  ended_at: '2026-11-29T06:00:00Z', job_name: 'dino', job_file: '', objects: [], printer_report: {}, finished_by: 'printer',
  lines: [
    { id: 41, part: 21, part_name: 'Head', implicit: false, object_name: '', qty_printed: 4, qty_skipped: 0, qty_good: 0, qty_rejected: 0 },
    { id: 42, part: 22, part_name: 'Leg', implicit: false, object_name: '', qty_printed: 8, qty_skipped: 1, qty_good: 0, qty_rejected: 0 },
  ],
  usages: [{ spool: 5, grams_used: '60.00' }],
}
const REVIEW: Run = {
  ...BASE, id: 33, status: 'needs_review',
  printer_report: { ended_at: '2026-11-29T06:00:00Z', state: 'finished', progress_pct: 100, grams: {}, hours: '2.00',
    estimate_minutes: 60, unknown_objects: ['wing'] },
  lines: [...BASE.lines, { id: 43, part: null, part_name: null, implicit: false, object_name: 'wing', qty_printed: 2, qty_skipped: 0, qty_good: 0, qty_rejected: 0 }],
}

function batch(runs: Run[]): Batch {
  return {
    id: 9, batch_no: 'MSM-20261129-01', printer: null, product: 10, qty_planned: 10, qty_good: 0, qty_rejected: 0,
    status: 'in_progress', started_at: null, ended_at: null, lithophane_units: [], assignments: [], runs,
  }
}

function server(me: object, runs: Run[], extra: Record<string, unknown> = {}) {
  return mockApi({
    'GET /me/': { body: me },
    'GET /printers/': { body: page([A1]) },
    'GET /products/': { body: page([DINO]) },
    'GET /spools/': { body: page([SPOOL]) },
    'GET /products/10/parts/': { body: PARTS },
    'GET /batches/9/': { body: batch(runs) },
    ...(extra as object),
  })
}

describe('review and QC per run', () => {
  it('picks a part for an unknown name and remembers it', async () => {
    const { calls } = server(PRODUCTION, [REVIEW], { 'POST /runs/33/resolve/': { body: BASE } })
    const { user } = renderApp('/batches/9', { token: 't' })
    const review = await screen.findByRole('group', { name: 'Review run 33' })
    await user.selectOptions(await within(review).findByLabelText(/wing/), '22')
    await user.click(within(review).getByRole('button', { name: 'Save parts' }))
    expect(await screen.findByText('Parts saved.')).toBeInTheDocument()
    expect(calls.find((c: Call) => c.path === '/runs/33/resolve/')!.body).toEqual({ parts: { wing: 22 }, remember: true })
  })

  it('confirms a waiting run without its spools when the printer gave them', async () => {
    const waiting: Run = { ...REVIEW, printer_report: { ...REVIEW.printer_report, unknown_objects: [], pending_reason: 'no_objects' } as Run['printer_report'] }
    const { calls } = server(PRODUCTION, [waiting], { 'POST /runs/33/finish/': { body: BASE } })
    const { user } = renderApp('/batches/9', { token: 't' })
    const run = await screen.findByRole('listitem', { name: 'Run 33' })
    expect(within(run).getByText(/the plate’s pieces are not known/)).toBeInTheDocument()
    await user.click(within(run).getByRole('button', { name: 'Finish run 33' }))
    const form = within(run).getByRole('form', { name: 'Finish run 33' })
    expect(within(form).getByText('Filament from the printer: spool #5 60 g.')).toBeInTheDocument()
    await user.type(await within(form).findByLabelText('Leg pieces'), '8')
    await user.click(within(form).getByRole('button', { name: 'Finish run' }))
    expect(await screen.findByText('Run finished. Next: QC.')).toBeInTheDocument()
    const body = calls.find((c: Call) => c.path === '/runs/33/finish/')!.body as Record<string, unknown>
    expect(body).toMatchObject({ spools: [], lines: [{ part: 22, qty_printed: 8 }] })
  })

  it('records QC per line and refuses counts that do not add up', async () => {
    const { calls } = server(PRODUCTION, [BASE], {
      'POST /runs/31/qc/': apiError(409, 'qty_mismatch', 'Good plus rejected must equal the 7 pieces of this line', {}),
    })
    const { user } = renderApp('/batches/9', { token: 't' })
    const qc = await screen.findByRole('form', { name: 'QC run 31' })
    expect(within(qc).getByLabelText('Leg good')).toHaveValue('7') // 8 printed, 1 skipped
    await user.clear(within(qc).getByLabelText('Leg good'))
    await user.type(within(qc).getByLabelText('Leg good'), '5')
    expect(within(qc).getByText('Leg: good plus rejected must be 7.')).toBeInTheDocument()
    expect(within(qc).getByRole('button', { name: 'Save QC' })).toBeDisabled()
    await user.clear(within(qc).getByLabelText('Leg rejected'))
    await user.type(within(qc).getByLabelText('Leg rejected'), '2')
    await user.click(within(qc).getByRole('button', { name: 'Save QC' }))
    expect(await within(qc).findByText('Good plus rejected must equal the 7 pieces of this line')).toBeInTheDocument()
    expect(calls.find((c: Call) => c.path === '/runs/31/qc/')!.body).toEqual({
      lines: [{ line: 41, qty_good: 4, qty_rejected: 0 }, { line: 42, qty_good: 5, qty_rejected: 2 }],
    })
  })

  it('records a failed run as all rejected', async () => {
    const { calls } = server(PRODUCTION, [{ ...BASE, outcome: 'failed' }], { 'POST /runs/31/qc/': { body: BASE } })
    const { user } = renderApp('/batches/9', { token: 't' })
    const qc = await screen.findByRole('group', { name: 'QC run 31' })
    await user.click(within(qc).getByRole('button', { name: 'Record QC: all rejected' }))
    expect(await screen.findByText(/QC saved/)).toBeInTheDocument()
    expect(calls.find((c: Call) => c.path === '/runs/31/qc/')!.body).toEqual({})
  })

  it('offers no QC without qc_printbatch', async () => {
    server({ ...PRODUCTION, permissions: PRODUCTION_PERMS.filter((p) => p !== 'production.qc_printbatch') }, [BASE])
    renderApp('/batches/9', { token: 't' })
    expect(await screen.findByRole('listitem', { name: 'Run 31' })).toBeInTheDocument()
    expect(screen.queryByRole('form', { name: 'QC run 31' })).not.toBeInTheDocument()
  })

  it('keeps the printer\'s end and failed outcome when confirming a waiting run', async () => {
    const stopped: Run = { ...REVIEW, outcome: 'stopped', usages: [],
      lines: BASE.lines, printer_report: { ...REVIEW.printer_report, unknown_objects: [], pending_reason: 'spools_not_matched' } as Run['printer_report'] }
    const { calls } = server(PRODUCTION, [stopped], { 'POST /runs/33/finish/': { body: BASE } })
    const { user } = renderApp('/batches/9', { token: 't' })
    const run = await screen.findByRole('listitem', { name: 'Run 33' })
    await user.click(within(run).getByRole('button', { name: 'Finish run 33' }))
    const form = within(run).getByRole('form', { name: 'Finish run 33' })
    expect(within(form).getByLabelText('Outcome')).toHaveValue('failed')
    await user.selectOptions(await within(form).findByLabelText('Spool 1'), '5')
    await user.type(within(form).getByLabelText('Grams used, spool 1'), '30')
    await user.click(within(form).getByRole('button', { name: 'Finish run' }))
    expect(await screen.findByText('Run finished. Next: QC.')).toBeInTheDocument()
    const body = calls.find((c: Call) => c.path === '/runs/33/finish/')!.body as Record<string, unknown>
    expect(body.ended_at).toBe(new Date('2026-11-29T06:00:00Z').toISOString())
    expect(body.outcome).toBe('failed')
    expect(body).not.toHaveProperty('lines') // the resolved lines stay
  })

  it('resolves names in two steps without sending the first again', async () => {
    let current: Run = { ...REVIEW, printer_report: { ...REVIEW.printer_report, unknown_objects: ['wing', 'tail'] } as Run['printer_report'] }
    const { calls } = server(PRODUCTION, [], {
      'GET /batches/9/': () => ({ body: batch([current]) }),
      'POST /runs/33/resolve/': () => {
        current = { ...current, printer_report: { ...current.printer_report, unknown_objects: ['tail'] } as Run['printer_report'] }
        return { body: current }
      },
    })
    const { user } = renderApp('/batches/9', { token: 't' })
    let review = await screen.findByRole('group', { name: 'Review run 33' })
    await user.selectOptions(await within(review).findByLabelText(/wing/), '22')
    await user.click(within(review).getByRole('button', { name: 'Save parts' }))
    await screen.findByText('Parts saved.')
    review = screen.getByRole('group', { name: 'Review run 33' })
    await user.selectOptions(await within(review).findByLabelText(/tail/), '21')
    await user.click(within(review).getByRole('button', { name: 'Save parts' }))
    const resolves = calls.filter((c: Call) => c.path === '/runs/33/resolve/')
    await screen.findByText('Parts saved.')
    expect(resolves.map((c) => c.body)).toEqual([{ parts: { wing: 22 }, remember: true }, { parts: { tail: 21 }, remember: true }])
  })

  it('lists runs waiting for a person on the dashboard', async () => {
    mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /dashboard/': { body: { role: 'Production Manager', printing_now: [] } },
      'GET /products/': { body: page([DINO]) },
      'GET /printers/': { body: page([A1]) },
      'GET /runs/?status=needs_review': { body: page([REVIEW]) },
    })
    renderApp('/', { token: 't' })
    const card = await screen.findByRole('region', { name: 'Runs waiting for a person' })
    expect(within(card).getByRole('link', { name: 'Run 33' })).toHaveAttribute('href', '/batches/9')
    expect(within(card).getByText('unknown object names')).toBeInTheDocument()
  })
})
