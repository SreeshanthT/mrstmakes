import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Batch, Printer, Product, Spool } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { PRODUCTION, renderApp } from '../../test/render'

const A1: Printer = { id: 1, code: 'A1-01', name: 'Bambu A1', model: 'A1', serial_no: '', status: 'free', avg_watts: 100, active: true }
const A2: Printer = { ...A1, id: 2, code: 'A1-02' }
const DINO: Product = { id: 10, sku: 'DINO-01', name: 'Dino', category: 'toy', tracking_level: 'batch', base_price: '0', reorder_level: 0, active: true }
const SPOOL: Spool = { id: 5, material: 'PLA', colour: 'white', brand: '', grams_initial: '1000', grams_left: '900', opened_at: null }
const BATCH: Batch = {
  id: 9, batch_no: 'MSM-20261129-01', printer: null, product: 10, qty_planned: 20, qty_good: 0, qty_rejected: 0,
  status: 'planned', started_at: null, ended_at: null, lithophane_units: [], assignments: [],
}

const posts = (calls: Call[]) => calls.filter((c) => c.method === 'POST')

describe('printers for a batch printed in runs', () => {
  it('plans a batch without a printer', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /printers/': { body: page([A1]) },
      'GET /products/': { body: page([DINO]) },
      'POST /batches/': { status: 201, body: BATCH },
      'GET /batches/9/': { body: BATCH },
      'GET /spools/': { body: page([SPOOL]) },
    })
    const { user } = renderApp('/batches/new', { token: 't' })
    await user.selectOptions(await screen.findByLabelText('Product'), '10')
    await user.type(screen.getByLabelText('Target quantity'), '20')
    await user.click(screen.getByRole('button', { name: 'Plan batch' }))
    expect(await screen.findByRole('heading', { name: 'MSM-20261129-01' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ product: 10, qty_planned: 20 })
    expect(screen.queryByRole('button', { name: 'Start printing' })).not.toBeInTheDocument()
    expect(within(screen.getByRole('list', { name: 'Batch progress' })).getByText('In progress')).toBeInTheDocument()
  })

  it('assigns two printers, shows a busy printer, and unassigns', async () => {
    let current = BATCH
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /printers/': { body: page([A1, A2]) },
      'GET /products/': { body: page([DINO]) },
      'GET /spools/': { body: page([SPOOL]) },
      'GET /batches/9/': () => ({ body: current }),
      'POST /batches/9/assign-printer/': (c: Call) => {
        const body = c.body as { printer: number; spools: { slot: string; spool: number }[] }
        if (body.printer === 2 && current.assignments!.length > 0 && calls.filter((x) => x.method === 'POST').length === 2) {
          return apiError(409, 'printer_busy', 'Printer A1-02 is printing for another batch', {})
        }
        const p = body.printer === 1 ? A1 : A2
        current = {
          ...current,
          assignments: [...current.assignments!, { printer: p.id, printer_code: p.code, assigned_at: '', slot_spools: {} }],
        }
        return { body: current }
      },
      'POST /printers/1/unassign/': () => {
        current = { ...current, assignments: current.assignments!.filter((a) => a.printer !== 1) }
        return { body: A1 }
      },
    })
    const { user } = renderApp('/batches/9', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Printers' })
    expect(within(panel).getByText('No printer prints for this batch yet.')).toBeInTheDocument()
    await user.selectOptions(within(panel).getByLabelText('Assign a printer'), '1')
    await user.selectOptions(await within(panel).findByLabelText('Spool for filament 1'), '5')
    await user.click(within(panel).getByRole('button', { name: 'Assign printer' }))
    expect(await within(panel).findByRole('button', { name: 'Unassign A1-01' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ printer: 1, spools: [{ slot: '1', spool: 5 }] })
    await user.selectOptions(within(panel).getByLabelText('Assign a printer'), '2')
    await user.click(within(panel).getByRole('button', { name: 'Assign printer' }))
    expect(await within(panel).findByText('Printer A1-02 is printing for another batch')).toBeInTheDocument()
    // the spool rows were cleared after the first assign: A1-02 does not get A1-01's spool
    expect(posts(calls)[1].body).toEqual({ printer: 2, spools: [] })
    await user.click(within(panel).getByRole('button', { name: 'Unassign A1-01' }))
    expect(await within(panel).findByText('No printer prints for this batch yet.')).toBeInTheDocument()
  })

  it('shows on the printers page which batch a printer prints for, moves and unassigns it', async () => {
    let printers: Printer[] = [{ ...A1, assignment: { batch: 9, batch_no: 'MSM-20261129-01' } }, A2]
    const other = { ...BATCH, id: 10, batch_no: 'MSM-20261129-02' }
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /printers/': () => ({ body: page(printers) }),
      'GET /batches/?status=planned': { body: page([BATCH, other]) },
      'GET /batches/?status=in_progress': { body: page([]) },
      'POST /batches/10/assign-printer/': (c: Call) => {
        const id = (c.body as { printer: number }).printer
        printers = printers.map((p) => (p.id === id ? { ...p, assignment: { batch: 10, batch_no: other.batch_no } } : p))
        return { body: other }
      },
      'POST /printers/1/unassign/': () => {
        printers = [{ ...A1, assignment: null }, A2]
        return { body: printers[0] }
      },
    })
    const { user } = renderApp('/printers', { token: 't' })
    expect(await screen.findByRole('link', { name: 'MSM-20261129-01' })).toHaveAttribute('href', '/batches/9')
    await user.selectOptions(await screen.findByLabelText('Assign A1-01 to a batch'), '10') // move it
    expect(await screen.findByRole('link', { name: 'MSM-20261129-02' })).toBeInTheDocument()
    expect(posts(calls)[0]).toMatchObject({ path: '/batches/10/assign-printer/', body: { printer: 1 } })
    await user.click(screen.getByRole('button', { name: 'Unassign A1-01' }))
    await waitFor(() => expect(screen.getAllByText('No batch')).toHaveLength(2))
  })
})
