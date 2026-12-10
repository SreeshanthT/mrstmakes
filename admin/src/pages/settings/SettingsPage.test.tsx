import { screen, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { SettingRow, Settings } from '../../api/types'
import { apiError, mockApi } from '../../test/api'
import { OWNER, PRODUCTION, renderApp } from '../../test/render'

function row(value: string, over: Partial<SettingRow> = {}): SettingRow {
  return { value, default: value, kind: 'decimal', min: '0', max: '1000', updated_at: null, updated_by: null, ...over }
}

const SETTINGS: Settings = {
  packing_cost: row('10.00'),
  profit_pct: row('35.00', { default: '30', updated_by: 'owner', updated_at: '2026-01-10T04:30:00Z' }),
  price_ending: row('9', { kind: 'integer', max: '9' }),
  min_profit_per_unit: row('100.00', { max: '100000' }),
  spool_low_grams: row('100', { kind: 'integer', max: '10000' }),
  brand_new_key: row('1'),
}

describe('settings', () => {
  it('shows every key in its group, unknown keys under Other', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /settings/': { body: SETTINGS }, 'GET /settings/tariffs/': { body: [] } })
    renderApp('/settings', { token: 't' })
    const costs = (await screen.findByRole('group', { name: 'Costs' }))
    expect(within(costs).getByLabelText('Packing cost (₹ per unit)')).toHaveValue('10.00')
    const pricing = screen.getByRole('group', { name: 'Pricing' })
    expect(within(pricing).getByLabelText('Profit (%)')).toHaveValue('35.00')
    expect(within(pricing).getByText(/Changed by owner/)).toBeInTheDocument()
    expect(within(pricing).getByLabelText('Minimum profit (₹ per unit)')).toHaveValue('100.00')
    expect(within(pricing).getByText(/0 turns it off/)).toBeInTheDocument()
    expect(within(screen.getByRole('group', { name: 'Other' })).getByLabelText('brand_new_key')).toHaveValue('1')
    expect(screen.getByRole('navigation', { name: 'Main' })).toHaveTextContent('Settings')
  })

  it('saves only the changed keys and shows what came back', async () => {
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /settings/': { body: SETTINGS }, 'GET /settings/tariffs/': { body: [] },
      'PATCH /settings/': {
        body: { ...SETTINGS, packing_cost: row('8.50', { default: '10.00', updated_by: 'owner' }) },
      },
    })
    const { user } = renderApp('/settings', { token: 't' })
    const input = await screen.findByLabelText('Packing cost (₹ per unit)')
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
    await user.clear(input)
    await user.type(input, '8.5 ')
    await user.click(screen.getByRole('button', { name: 'Save 1 change' }))
    expect(await screen.findByText('Saved 1 setting.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ packing_cost: '8.5' })
    expect(screen.getByLabelText('Packing cost (₹ per unit)')).toHaveValue('8.50')
    expect(within(screen.getByRole('group', { name: 'Costs' })).getByText(/Changed by owner/)).toBeInTheDocument()
  })

  it('picks the payment mode from a list and types the contacts as text', async () => {
    const payment: Settings = {
      ...SETTINGS,
      store_payment_mode: { value: 'offline', default: 'offline', kind: 'choice', choices: ['offline', 'razorpay'],
        updated_at: null, updated_by: null },
      store_contact_instagram: { value: '', default: '', kind: 'text', max_length: 30,
        format: 'letters, digits, dots and underscores, without the @', updated_at: null, updated_by: null },
    }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER }, 'GET /settings/': { body: payment }, 'GET /settings/tariffs/': { body: [] },
      'PATCH /settings/': { body: payment },
    })
    const { user } = renderApp('/settings', { token: 't' })
    const group = await screen.findByRole('group', { name: 'Store payments' })
    const mode = within(group).getByLabelText('How customers pay')
    expect(mode).toHaveValue('offline')
    expect(within(group).getByRole('option', { name: 'Online (Razorpay)' })).toBeInTheDocument()
    expect(within(group).getByText(/Default Offline \(WhatsApp \/ Instagram\)\./)).toBeInTheDocument()
    const handle = within(group).getByLabelText('Instagram handle')
    expect(handle).toHaveAttribute('maxLength', '30')
    expect(within(group).getByText(/without the @, or leave it empty/)).toBeInTheDocument()
    await user.selectOptions(mode, 'razorpay')
    await user.type(handle, 'mrstmakes')
    await user.click(screen.getByRole('button', { name: 'Save 2 changes' }))
    expect(await screen.findByText('Saved 2 settings.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({
      store_payment_mode: 'razorpay', store_contact_instagram: 'mrstmakes',
    })
  })

  it('switches made-to-order batches between automatic and manual', async () => {
    const mode: Settings = {
      ...SETTINGS,
      production_batch_mode: { value: 'auto', default: 'auto', kind: 'choice', choices: ['auto', 'manual'],
        updated_at: null, updated_by: null },
    }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER }, 'GET /settings/': { body: mode }, 'GET /settings/tariffs/': { body: [] },
      'PATCH /settings/': { body: mode },
    })
    const { user } = renderApp('/settings', { token: 't' })
    const group = await screen.findByRole('group', { name: 'Printing' })
    const select = within(group).getByLabelText('Batches for made-to-order items')
    expect(select).toHaveValue('auto')
    expect(within(group).getByText(/Default Automatic\./)).toBeInTheDocument()
    await user.selectOptions(select, 'manual')
    await user.click(screen.getByRole('button', { name: 'Save 1 change' }))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ production_batch_mode: 'manual' })
  })

  it('treats phone numbers as text and shows a broken stored choice', async () => {
    const odd: Settings = {
      ...SETTINGS,
      store_payment_mode: { value: 'broken', default: 'offline', kind: 'choice', choices: ['offline', 'razorpay'],
        updated_at: null, updated_by: null },
      store_contact_whatsapp: { value: '919876543210', default: '', kind: 'text', max_length: 15,
        updated_at: null, updated_by: null },
    }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER }, 'GET /settings/': { body: odd }, 'GET /settings/tariffs/': { body: [] },
      'PATCH /settings/': { body: odd },
    })
    const { user } = renderApp('/settings', { token: 't' })
    const mode = await screen.findByLabelText('How customers pay')
    expect(mode).toHaveValue('broken')
    const phone = screen.getByLabelText('WhatsApp number')
    await user.clear(phone)
    await user.type(phone, '0919876543210')
    await user.selectOptions(mode, 'offline')
    await user.click(screen.getByRole('button', { name: 'Save 2 changes' }))
    expect(await screen.findByText('Saved 2 settings.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({
      store_payment_mode: 'offline', store_contact_whatsapp: '0919876543210',
    })
  })

  it('treats 30 and 30.00 as the same value', async () => {
    const stored = { ...SETTINGS, profit_pct: row('30.00', { default: '30' }) }
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /settings/': { body: stored } })
    const { user } = renderApp('/settings', { token: 't' })
    const input = await screen.findByLabelText('Profit (%)')
    expect(screen.queryByRole('button', { name: 'Use the defaults for pricing' })).not.toBeInTheDocument()
    await user.clear(input)
    await user.type(input, '30')
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
  })

  it('puts each API error under its field and keeps the typed values', async () => {
    mockApi({
      'GET /me/': { body: OWNER },
      'GET /settings/': { body: SETTINGS }, 'GET /settings/tariffs/': { body: [] },
      'PATCH /settings/': apiError(400, 'validation_error', 'Some settings are not valid', {
        price_ending: ['Must be between 0 and 9.'],
      }),
    })
    const { user } = renderApp('/settings', { token: 't' })
    const input = await screen.findByLabelText('Price ending (digit)')
    await user.clear(input)
    await user.type(input, '12')
    await user.click(screen.getByRole('button', { name: 'Save 1 change' }))
    expect(await screen.findByText('Must be between 0 and 9.')).toBeInTheDocument()
    expect(screen.getByLabelText('Price ending (digit)')).toHaveValue('12')
    expect(screen.getByLabelText('Price ending (digit)')).toHaveAttribute('aria-invalid', 'true')
    await user.click(screen.getByRole('button', { name: 'Undo changes' }))
    expect(screen.getByLabelText('Price ending (digit)')).toHaveValue('9')
    expect(screen.queryByText('Must be between 0 and 9.')).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled()
  })

  it('shows a network failure in the banner', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /settings/': { body: SETTINGS }, 'GET /settings/tariffs/': { body: [] } })
    const { user } = renderApp('/settings', { token: 't' })
    const input = await screen.findByLabelText('Profit (%)')
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('Failed to fetch')))
    await user.clear(input)
    await user.type(input, '40')
    await user.click(screen.getByRole('button', { name: 'Save 1 change' }))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByLabelText('Profit (%)')).toHaveValue('40')
  })

  it('fills in a group’s defaults without saving', async () => {
    const { calls } = mockApi({ 'GET /me/': { body: OWNER }, 'GET /settings/': { body: SETTINGS }, 'GET /settings/tariffs/': { body: [] } })
    const { user } = renderApp('/settings', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Use the defaults for pricing' }))
    expect(screen.getByLabelText('Profit (%)')).toHaveValue('30')
    expect(screen.getByRole('button', { name: 'Save 1 change' })).toBeEnabled()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('says when the print profiles changed since the estimate was calibrated', async () => {
    const withEstimate = { ...SETTINGS, lithophane_density: row('1.240000', { kind: 'precise', max: '3' }) }
    mockApi({
      'GET /me/': { body: OWNER }, 'GET /settings/': { body: withEstimate }, 'GET /settings/tariffs/': { body: [] },
      'GET /settings/calibration/': { body: { lithophane: { calibrated_at: null, stale: true } } },
    })
    renderApp('/settings', { token: 't' })
    const group = (await screen.findByText('Lithophane', { selector: 'legend' })).closest('fieldset')!
    expect(await within(group).findByRole('note')).toHaveTextContent('calibrate_estimate lithophane')
  })

  it('shows no calibration notice while the estimate matches the profiles', async () => {
    const withEstimate = { ...SETTINGS, lithophane_density: row('1.240000', { kind: 'precise', max: '3' }) }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER }, 'GET /settings/': { body: withEstimate }, 'GET /settings/tariffs/': { body: [] },
      'GET /settings/calibration/': { body: { lithophane: { calibrated_at: '2026-12-03T10:00:00Z', stale: false } } },
    })
    renderApp('/settings', { token: 't' })
    await screen.findByText('Lithophane', { selector: 'legend' })
    await vi.waitFor(() => expect(calls.some((c) => c.path === '/settings/calibration/')).toBe(true))
    expect(screen.queryByRole('note')).not.toBeInTheDocument()
  })

  it('is read only without the change permission', async () => {
    const reader = { ...OWNER, permissions: OWNER.permissions.filter((p) => p !== 'core.change_setting') }
    mockApi({ 'GET /me/': { body: reader }, 'GET /settings/': { body: SETTINGS }, 'GET /settings/tariffs/': { body: [] } })
    renderApp('/settings', { token: 't' })
    expect(await screen.findByLabelText('Profit (%)')).toBeDisabled()
    expect(screen.queryByRole('button', { name: /Save/ })).not.toBeInTheDocument()
    expect(screen.getByText('You can view these settings but not change them.')).toBeInTheDocument()
  })

  it('is not offered to the Production Manager', async () => {
    const { calls } = mockApi({ 'GET /me/': { body: PRODUCTION } })
    renderApp('/settings', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(screen.getByRole('navigation', { name: 'Main' })).not.toHaveTextContent('Settings')
    expect(calls.some((c) => c.path === '/settings/')).toBe(false)
  })
})
