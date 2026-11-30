import { act, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Dashboard, LiveStatus, Printer } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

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

describe('live follow-ups', () => {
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
