import { act, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Batch, Dashboard, LiveStatus, Printer, Product, Spool } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'
import { toLocalInput } from '../../format'

const now = () => new Date().toISOString()

function live(over: Partial<LiveStatus> = {}): LiveStatus {
  return {
    online: true, last_seen: now(), reported_at: now(), state: 'printing', job_name: 'dino plate', job_file: 'dino.3mf',
    progress_pct: 42, layer: 88, total_layers: 210, remaining_min: 61, nozzle_temp: '219.6', bed_temp: '65.0',
    error_code: '', estimate_minutes: 120, estimate_grams: { '1': '88.50' }, ...over,
  }
}

const LAN: Printer = {
  id: 1, code: 'A1-01', name: 'Bambu Lab A1', model: 'A1', serial_no: 'SN1', status: 'busy', avg_watts: 100,
  active: true, purchase_cost: '30000.00', resale_value: '0.00', parts_budget: '0.00', life_hours: 5000,
  connection: 'bambu_lan', host: '192.168.1.40', access_code_set: true, live: live(),
}
const PLAIN: Printer = { ...LAN, id: 2, code: 'A1-02', connection: 'none', host: '', access_code_set: false, live: null }
const OFF: Printer = { ...LAN, id: 3, code: 'A1-03', live: live({ online: false }) }

afterEach(() => {
  vi.useRealTimers()
})

describe('live printers', () => {
  it('shows each printer live: printing with progress, offline, not connected', async () => {
    mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /printers/': { body: page([LAN, PLAIN, OFF]) } })
    renderApp('/printers', { token: 't' })
    const row = (await screen.findByText('A1-01', { selector: 'strong' })).closest('tr')!
    expect(within(row).getByText('Printing')).toBeInTheDocument()
    expect(within(row).getByLabelText(/Progress: 42 %, 1 h 1 min left, layer 88 of 210/)).toBeInTheDocument()
    expect(within(row).getByText('dino plate')).toBeInTheDocument()
    expect(within(row).getByText(/Nozzle 219.6 °C/)).toBeInTheDocument()
    expect(within(screen.getByText('A1-02', { selector: 'strong' }).closest('tr')!).getByText('Not connected')).toBeInTheDocument()
    expect(within(screen.getByText('A1-03', { selector: 'strong' }).closest('tr')!).getByText('Offline')).toBeInTheDocument()
  })

  it('refreshes every 10 seconds while the page is visible', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let pct = 42
    const { calls } = mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /printers/': () => ({ body: page([{ ...LAN, live: live({ progress_pct: pct }) }]) }),
    })
    renderApp('/printers', { token: 't' })
    await screen.findByLabelText(/Progress: 42 %/)
    pct = 55
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000)
    })
    expect(await screen.findByLabelText(/Progress: 55 %/)).toBeInTheDocument()
    const loads = calls.filter((c) => c.path === '/printers/').length
    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000)
    })
    expect(calls.filter((c) => c.path === '/printers/').length).toBe(loads)
    Object.defineProperty(document, 'visibilityState', { value: 'visible', configurable: true })
  })

  it('lets the Owner connect a printer; the code is sent only when typed', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /printers/': { body: page([PLAIN]) },
      'PATCH /printers/2/': (c: Call) => ({ body: { ...PLAIN, ...(c.body as object), access_code_set: true } }),
    })
    const { user } = renderApp('/printers', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit A1-02' }))
    await user.selectOptions(screen.getByLabelText('Connection'), 'bambu_lan')
    await user.type(screen.getByLabelText('IP address'), '192.168.1.41')
    await user.type(screen.getByLabelText('Access code'), 'a1B2c3D4')
    await user.click(screen.getByRole('button', { name: 'Save printer' }))
    await screen.findByRole('button', { name: 'Add printer' })
    const body = calls.find((c) => c.method === 'PATCH')!.body as Record<string, unknown>
    expect(body).toMatchObject({ connection: 'bambu_lan', host: '192.168.1.41', serial_no: 'SN1', access_code: 'a1B2c3D4' })
  })

  it('keeps or removes a stored code, and shows the API field errors', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /printers/': { body: page([LAN]) },
      'PATCH /printers/1/': apiError(400, 'validation_error', 'Some inputs are not valid', {
        host: ['A LAN printer needs its IP address.'],
      }),
    })
    const { user } = renderApp('/printers', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit A1-01' }))
    expect(screen.getByText(/Set\. Leave empty to keep it/)).toBeInTheDocument()
    expect(screen.getByLabelText('Access code')).toHaveValue('')
    await user.click(screen.getByRole('button', { name: 'Save printer' }))
    expect(await screen.findByText('A LAN printer needs its IP address.')).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'PATCH')[0].body).not.toHaveProperty('access_code')
    await user.click(screen.getByLabelText(/Remove the stored/))
    await user.click(screen.getByRole('button', { name: 'Save printer' }))
    expect(calls.filter((c) => c.method === 'PATCH')[1].body).toMatchObject({ access_code: '' })
  })

  it('does not offer the connection to the Production Manager', async () => {
    mockApi({ 'GET /me/': { body: PRODUCTION }, 'GET /printers/': { body: page([LAN]) } })
    renderApp('/printers', { token: 't' })
    await screen.findByText('A1-01', { selector: 'strong' })
    expect(screen.queryByRole('button', { name: /Edit/ })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Access code')).not.toBeInTheDocument()
  })

  it('shows live state and progress on the dashboard', async () => {
    const dash: Dashboard = {
      role: 'Production Manager',
      printing_now: [{ id: 7, batch: 'MSM-1', printer: 'A1-01', product: 'DSK-001', qty: 10, started_at: now() }],
      printers: [{ printer: 'A1-01', status: 'busy' }],
    }
    mockApi({
      'GET /me/': { body: PRODUCTION },
      'GET /dashboard/': { body: dash },
      'GET /products/': { body: page([]) },
      'GET /printers/': { body: page([LAN]) },
    })
    renderApp('/', { token: 't' })
    const printing = await screen.findByRole('region', { name: 'Printing now' })
    expect(await within(printing).findByLabelText(/Progress: 42 %/)).toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Printers' })).getByText('Printing')).toBeInTheDocument()
  })
})

// --- batch page -------------------------------------------------------------------------------------
const DINO: Product = {
  id: 10, sku: 'DSK-001', name: 'Desk dino', category: 'decor', tracking_level: 'batch', base_price: '149.00',
  reorder_level: 12, active: true,
}
const SPOOLS: Spool[] = [
  { id: 1, material: 'PLA', colour: 'white', brand: 'Bambu', grams_initial: '1000.00', grams_left: '910.00', opened_at: null },
  { id: 2, material: 'PLA', colour: 'black', brand: 'Bambu', grams_initial: '1000.00', grams_left: '500.00', opened_at: null },
]
const STARTED = '2026-01-10T04:30:00Z'

function batch(over: Partial<Batch> = {}): Batch {
  return {
    id: 7, batch_no: 'MSM-20261125-P1-02', printer: 1, product: 10, qty_planned: 10, qty_good: 0, qty_rejected: 0,
    status: 'planned', started_at: null, ended_at: null, lithophane_units: [], job_name: '', job_file: '',
    slot_spools: {}, printer_report: {}, finished_by: '', ...over,
  }
}

function batchServer(b: Batch, extra: Record<string, unknown> = {}) {
  return mockApi({
    'GET /me/': { body: PRODUCTION },
    'GET /printers/': { body: page([LAN]) },
    'GET /printers/1/': { body: LAN },
    'GET /products/': { body: page([DINO]) },
    'GET /spools/': { body: page(SPOOLS) },
    'GET /batches/7/': { body: b },
    ...(extra as object),
  })
}

describe('batch page with a connected printer', () => {
  it('sends which spool feeds each filament at Start', async () => {
    const { calls } = batchServer(batch(), {
      'POST /batches/7/start/': { body: batch({ status: 'printing', started_at: STARTED }) },
    })
    const { user } = renderApp('/batches/7', { token: 't' })
    await screen.findAllByRole('option', { name: /#1 PLA white/ })
    await user.selectOptions(screen.getByLabelText('Spool for filament 1'), '1')
    await user.click(screen.getByRole('button', { name: 'Add filament' }))
    await user.selectOptions(screen.getByLabelText('Spool for filament 2'), '2')
    await user.click(screen.getByRole('button', { name: 'Start printing' }))
    await screen.findByText('Printing started.')
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      spools: [{ slot: '1', spool: 1 }, { slot: '2', spool: 2 }],
    })
  })

  it('refuses the same filament number twice before sending', async () => {
    const { calls } = batchServer(batch())
    const { user } = renderApp('/batches/7', { token: 't' })
    await screen.findAllByRole('option', { name: /#1 PLA white/ })
    await user.selectOptions(screen.getByLabelText('Spool for filament 1'), '1')
    await user.click(screen.getByRole('button', { name: 'Add filament' }))
    const second = screen.getByLabelText('Filament number, row 2')
    await user.clear(second)
    await user.type(second, '1')
    await user.selectOptions(screen.getAllByRole('combobox')[1], '2')
    expect(screen.getByText('Each filament number can be used once.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start printing' })).toBeDisabled()
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows the printer live while printing', async () => {
    batchServer(batch({ status: 'printing', started_at: STARTED, job_name: 'dino plate' }))
    renderApp('/batches/7', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Printer now' })
    expect(within(panel).getByLabelText(/Progress: 42 %/)).toBeInTheDocument()
    expect(within(panel).getByText('Printing')).toBeInTheDocument()
  })

  it('fills the Finish form from the printer when a person must confirm', async () => {
    const pending = batch({
      status: 'printing', started_at: STARTED, job_name: 'dino plate', slot_spools: { '1': 1 },
      printer_report: {
        ended_at: '2026-01-10T06:30:00Z', state: 'finished', progress_pct: 100, hours: '2.00', estimate_minutes: 120,
        grams: { '1': '50.00', '2': '20.00' }, pending_reason: 'spools_not_matched',
      },
    })
    batchServer(pending)
    renderApp('/batches/7', { token: 't' })
    const report = await screen.findByRole('region', { name: 'From the printer' })
    expect(within(report).getByText(/not every filament has a spool/)).toBeInTheDocument()
    expect(within(report).getByText('2.00 h')).toBeInTheDocument()
    const finish = await screen.findByRole('region', { name: 'Finish printing' })
    expect(await within(finish).findByLabelText('Grams used, spool 1')).toHaveValue('50.00')
    expect(within(finish).getByLabelText('Grams used, spool 2')).toHaveValue('20.00')
    expect(within(finish).getByLabelText('Spool 1')).toHaveValue('1')
    expect(within(finish).getByLabelText('Spool 2')).toHaveValue('')
    expect(within(finish).getByText(/When the printer reported the end/)).toBeInTheDocument()
  })

  it('shows what the printer did after it finished the batch', async () => {
    batchServer(batch({
      status: 'printed', started_at: STARTED, ended_at: '2026-01-10T06:30:00Z', finished_by: 'printer',
      printer_report: {
        ended_at: '2026-01-10T06:30:00Z', state: 'failed', progress_pct: 40, hours: '2.00', estimate_minutes: 120,
        grams: { '1': '36.00' },
      },
    }))
    renderApp('/batches/7', { token: 't' })
    const report = await screen.findByRole('region', { name: 'From the printer' })
    expect(within(report).getByText('Failed')).toBeInTheDocument()
    expect(within(report).getByText('filament 1: 36.00 g')).toBeInTheDocument()
    expect(within(report).getByText('The printer')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Printer now' })).not.toBeInTheDocument()
  })
})

describe('live follow-ups', () => {
  it('fills the Finish form when the printer report arrives on a poll, without flicker', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    let current = batch({ status: 'printing', started_at: STARTED, job_name: 'dino plate', slot_spools: { '1': 1 } })
    batchServer(current, { 'GET /batches/7/': () => ({ body: current }) })
    renderApp('/batches/7', { token: 't' })
    const finish = await screen.findByRole('region', { name: 'Finish printing' })
    expect(await within(finish).findByLabelText('Grams used, spool 1')).toHaveValue('')
    current = {
      ...current,
      printer_report: {
        ended_at: '2026-01-10T06:30:20Z', state: 'finished', progress_pct: 100, hours: '2.00', estimate_minutes: 120,
        grams: { '1': '50.00' }, pending_reason: 'spool_too_low',
      },
    }
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000)
    })
    const form = await screen.findByRole('region', { name: 'Finish printing' })
    expect(await within(form).findByLabelText('Grams used, spool 1')).toHaveValue('50.00')
    expect(within(form).getByLabelText('Spool 1')).toHaveValue('1')
    // the end time is rounded up to the minute, so it is never before the start
    expect(within(form).getByLabelText('Ended at')).toHaveValue(toLocalInput(new Date('2026-01-10T06:31:00Z')))
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10_000)
    })
    expect(screen.getByRole('region', { name: 'From the printer' })).toBeInTheDocument()
  })

  it('adds up grams when two filaments share a spool', async () => {
    batchServer(batch({
      status: 'printing', started_at: STARTED, slot_spools: { '1': 2, '2': 2 },
      printer_report: {
        ended_at: '2026-01-10T06:30:00Z', state: 'finished', progress_pct: 100, hours: '2.00', estimate_minutes: 120,
        grams: { '1': '50.00', '2': '20.00' }, pending_reason: 'spool_too_low',
      },
    }))
    renderApp('/batches/7', { token: 't' })
    const finish = await screen.findByRole('region', { name: 'Finish printing' })
    expect(await within(finish).findByLabelText('Grams used, spool 1')).toHaveValue('70.00')
    expect(within(finish).queryByLabelText('Grams used, spool 2')).not.toBeInTheDocument()
  })

  it('does not poll a dashboard without production sections', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    // a dashboard without production sections is not polled
    const dash: Dashboard = { role: 'Owner', orders_by_status: { new: 1 } }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /dashboard/': { body: dash },
      'GET /printers/': { body: page([LAN]) },
      'GET /products/': { body: page([]) },
    })
    renderApp('/', { token: 't' })
    await screen.findByRole('region', { name: 'Orders' })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000)
    })
    expect(calls.filter((c) => c.path === '/printers/').length).toBe(1)
    expect(calls.filter((c) => c.path === '/dashboard/').length).toBe(1)
  })

  it('never removes the code when the printer is switched to not connected', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /printers/': { body: page([LAN]) },
      'PATCH /printers/1/': (c: Call) => ({ body: { ...LAN, ...(c.body as object) } }),
    })
    const { user } = renderApp('/printers', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit A1-01' }))
    await user.click(screen.getByLabelText(/Remove the stored/))
    await user.selectOptions(screen.getByLabelText('Connection'), 'none')
    await user.click(screen.getByRole('button', { name: 'Save printer' }))
    await screen.findByRole('button', { name: 'Add printer' })
    expect(calls.find((c) => c.method === 'PATCH')!.body).not.toHaveProperty('access_code')
  })
})
