import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Tariff } from '../../api/types'
import { apiError, mockApi, type Call } from '../../test/api'
import { OWNER, renderApp } from '../../test/render'
import { slotProblem, tomorrowIst } from './tariffRules'

const SEED: Tariff = {
  id: 1, effective_from: '2000-01-01', note: 'Flat rate before time-of-day tariffs', in_force: true,
  slots: [{ start: '00:00', end: '00:00', rate_per_kwh: '8.00' }], created_at: '2026-11-28T00:00:00Z',
}

function routes(me: object, extra = {}) {
  return { 'GET /me/': { body: me }, 'GET /settings/': { body: {} }, 'GET /settings/tariffs/': { body: [SEED] }, ...extra }
}

describe('electricity tariff', () => {
  it('lists tariffs and saves a time-of-day one', async () => {
    let tariffs = [SEED]
    const { calls } = mockApi(routes(OWNER, {
      'GET /settings/tariffs/': () => ({ body: tariffs }),
      'POST /settings/tariffs/': (c: Call) => {
        tariffs = [{ ...SEED, id: 2, in_force: false, ...(c.body as object) } as Tariff, ...tariffs]
        return { status: 201, body: tariffs[0] }
      },
    }))
    const { user } = renderApp('/settings', { token: 't' })
    const seed = await screen.findByRole('listitem', { name: 'Tariff from 2000-01-01' })
    expect(within(seed).getByText('In force')).toBeInTheDocument()
    expect(within(seed).getByText('All day: ₹8.00 per kWh')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Add tariff' }))
    const form = screen.getByRole('form', { name: 'Add tariff' })
    for (const [i, rate] of [['1', '6'], ['2', '9'], ['3', '4']]) {
      await user.type(within(form).getByLabelText(`Slot ${i} rate, ₹ per kWh`), rate)
    }
    await user.type(within(form).getByLabelText('Note'), 'KSEB ToD')
    await user.click(within(form).getByRole('button', { name: 'Save tariff' }))
    expect(await screen.findByText('06:00–18:00: ₹6 per kWh')).toBeInTheDocument()
    const body = calls.find((c) => c.method === 'POST')!.body as { slots: unknown[]; note: string }
    expect(body.note).toBe('KSEB ToD')
    expect(body.slots).toEqual([
      { start: '06:00', end: '18:00', rate_per_kwh: '6' },
      { start: '18:00', end: '22:00', rate_per_kwh: '9' },
      { start: '22:00', end: '06:00', rate_per_kwh: '4' },
    ])
  })

  it('shows a gap and keeps save off, and shows an API error', async () => {
    mockApi(routes(OWNER, {
      'POST /settings/tariffs/': apiError(400, 'tariff_exists', 'A tariff from that day already exists.', {
        effective_from: ['Choose another day; a started tariff is never changed.'],
      }),
    }))
    const { user } = renderApp('/settings', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add tariff' }))
    const form = screen.getByRole('form', { name: 'Add tariff' })
    for (const i of ['1', '2', '3']) await user.type(within(form).getByLabelText(`Slot ${i} rate, ₹ per kWh`), '5')
    await user.click(within(form).getByRole('button', { name: 'Remove slot 2' }))
    expect(within(form).getByText('No rate from 18:00 to 22:00.')).toBeInTheDocument()
    expect(within(form).getByRole('button', { name: 'Save tariff' })).toBeDisabled()
    await user.click(within(form).getByRole('button', { name: 'Add slot' }))
    await user.type(within(form).getByLabelText('Slot 3 from'), '18:00')
    await user.type(within(form).getByLabelText('Slot 3 to'), '22:00')
    await user.type(within(form).getByLabelText('Slot 3 rate, ₹ per kWh'), '9')
    await user.click(within(form).getByRole('button', { name: 'Save tariff' }))
    expect(await within(form).findByText('Choose another day; a started tariff is never changed.')).toBeInTheDocument()
  })

  it('shows tariffs but no add button without the change permission', async () => {
    const viewer = { ...OWNER, is_superuser: false, permissions: OWNER.permissions.filter((p) => p !== 'core.change_setting') }
    mockApi(routes(viewer))
    renderApp('/settings', { token: 't' })
    expect(await screen.findByRole('listitem', { name: 'Tariff from 2000-01-01' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Add tariff' })).not.toBeInTheDocument()
  })
})

describe('slot rules', () => {
  it('matches the API', () => {
    const rate = '5'
    expect(slotProblem([{ start: '00:00', end: '00:00', rate_per_kwh: rate }])).toBeNull()
    expect(slotProblem([{ start: '05:30', end: '05:30', rate_per_kwh: rate }])).toBeNull()
    expect(slotProblem([{ start: '00:00', end: '18:00', rate_per_kwh: rate }, { start: '18:00', end: '00:00', rate_per_kwh: rate }])).toBeNull()
    expect(slotProblem([{ start: '06:00', end: '18:00', rate_per_kwh: rate }, { start: '17:00', end: '06:00', rate_per_kwh: rate }]))
      .toBe('Slots overlap at 17:00.')
    expect(slotProblem([{ start: '6am', end: '18:00', rate_per_kwh: rate }])).toBe('Times are HH:MM, for example 06:00.')
    expect(slotProblem([{ start: '00:00', end: '00:00', rate_per_kwh: '6.005' }])).toBe('Each rate is a number from 0 to 100000 with up to 2 decimals.')
    expect(slotProblem([{ start: '00:00', end: '00:00', rate_per_kwh: '.5' }])).toBeNull()
    expect(slotProblem([{ start: '00:00', end: '00:00', rate_per_kwh: '150000' }])).toMatch(/100000/)
    expect(slotProblem([])).toBe('Add at least one slot.')
  })
})


describe('the default date', () => {
  it('is tomorrow in IST, also late at night in UTC', () => {
    // 2026-11-28 20:00 UTC is 2026-11-29 01:30 IST: tomorrow in IST is the 30th
    expect(tomorrowIst(new Date('2026-11-28T20:00:00Z'))).toBe('2026-11-30')
    expect(tomorrowIst(new Date('2026-11-28T10:00:00Z'))).toBe('2026-11-29')
  })
})
