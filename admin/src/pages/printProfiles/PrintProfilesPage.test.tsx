import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { ProfileDefaults, ProfileFields, SlicerImport, SlicerProfile } from '../../api/types'
import { apiError, mockApi } from '../../test/api'
import { OWNER, PRODUCTION, renderApp, SUPPORT } from '../../test/render'
import { advancedText, parseAdvanced } from './profileValues'

const version = (number: number, overrides = {}) => ({
  id: number * 10, number, overrides, note: number === 1 ? 'Seeded' : 'stronger', created_by: 'owner',
  created_at: '2026-12-03T10:00:00Z',
})
const MACHINE: SlicerProfile = {
  id: 1, name: 'Bambu Lab A1 0.4 nozzle', kind: 'machine', base_preset: 'machine_a1_0.4.json', active: true,
  current: version(1), updated_at: '2026-12-03T10:00:00Z',
}
const LITHO: SlicerProfile = {
  ...MACHINE, id: 2, name: 'Lithophane 0.12 mm', kind: 'process', base_preset: 'process_lithophane.json',
  current: version(2, { wall_loops: '3', bridge_flow: '0.9' }),
}
const PLA: SlicerProfile = { ...MACHINE, id: 3, name: 'PLA Basic', kind: 'filament', base_preset: 'filament_pla.json' }
const FINE: SlicerProfile = { ...LITHO, id: 4, name: 'Lithophane 0.08 mm', current: version(1, { layer_height: '0.08' }) }
const FIELDS: ProfileFields = {
  curated: {
    process: {
      layer_height: { label: 'Layer height', type: 'number', min: 0.04, max: 0.4, unit: 'mm' },
      wall_loops: { label: 'Wall loops', type: 'int', min: 0, max: 20 },
      wall_generator: { label: 'Wall generator', type: 'choice', choices: ['classic', 'arachne'] },
      outer_wall_speed: { label: 'Outer wall speed', type: 'number', min: 5, max: 1000, unit: 'mm/s' },
    },
    filament: { nozzle_temperature: { label: 'Nozzle temperature', type: 'int', min: 150, max: 320, unit: '°C' } },
    machine: {},
  },
  base_presets: [
    { file: 'machine_a1_0.4.json', kind: 'machine', name: 'Bambu Lab A1 0.4 nozzle' },
    { file: 'process_lithophane.json', kind: 'process', name: 'MSM lithophane 0.12mm @A1' },
    { file: 'filament_pla.json', kind: 'filament', name: 'Bambu PLA Basic @BBL A1' },
  ],
}
const DEFAULTS: ProfileDefaults = {
  slicer_machine_profile: 1, lithophane_process_profile: 2, lithophane_filament_profile: 3,
  honeycomb_process_profile: null, honeycomb_filament_profile: null, honeycomb_white_filament_profile: null,
}

function routes(me: object, extra = {}) {
  return {
    'GET /me/': { body: me },
    'GET /slicer-profiles/': { body: [MACHINE, LITHO, PLA, FINE] },
    'GET /slicer-profiles/fields/': { body: FIELDS },
    'GET /slicer-profiles/defaults/': { body: DEFAULTS },
    'GET /slicer-profiles/2/settings/': { body: { version: 2, settings: { layer_height: '0.12', wall_loops: '3' } } },
    'GET /slicer-profiles/2/versions/': { body: [version(2, { wall_loops: '3', bridge_flow: '0.9' }), version(1)] },
    ...extra,
  }
}

describe('print profiles page', () => {
  it('is in the menu for the Owner and Production Manager, not for Support', async () => {
    for (const me of [OWNER, PRODUCTION]) {
      mockApi(routes(me))
      const { unmount } = renderApp('/print-profiles', { token: 't' })
      expect(await screen.findByRole('link', { name: 'Print profiles' })).toBeInTheDocument()
      expect(within(await screen.findByRole('table')).getAllByText('Lithophane 0.08 mm')[0]).toBeInTheDocument()
      unmount()
    }
    mockApi(routes(SUPPORT, { 'GET /orders/': { body: { count: 0, next: null, previous: null, results: [] } } }))
    renderApp('/', { token: 't' })
    await screen.findByRole('navigation', { name: 'Main' })
    expect(screen.queryByRole('link', { name: 'Print profiles' })).not.toBeInTheDocument()
  })

  it('lists profiles with their version and saves only the changed defaults', async () => {
    const { calls } = mockApi(routes(OWNER, { 'PATCH /slicer-profiles/defaults/': { body: { ...DEFAULTS, lithophane_process_profile: 4 } } }))
    const { user } = renderApp('/print-profiles', { token: 't' })
    const row = within(await screen.findByRole('table')).getAllByText('Lithophane 0.12 mm')[0].closest('tr')!
    expect(within(row).getByText('v2 · 2 changed')).toBeInTheDocument()
    const defaults = screen.getByRole('region', { name: 'Defaults' })
    const process = within(defaults).getByLabelText('Lithophane process')
    expect(within(process).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Lithophane 0.12 mm', 'Lithophane 0.08 mm',
    ])
    expect(within(within(defaults).getByLabelText('Honeycomb process')).getAllByRole('option')[0]).toHaveTextContent('None yet')
    await user.selectOptions(process, '4')
    await user.click(within(defaults).getByRole('button', { name: 'Save defaults' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ lithophane_process_profile: 4 })
    expect(await screen.findByText('Defaults saved.')).toBeInTheDocument()
  })

  it('shows a profile read-only to someone who may not change it', async () => {
    const viewer = { ...PRODUCTION, permissions: PRODUCTION.permissions.filter((p) => !/(add|change)_slicerprofile/.test(p)) }
    mockApi(routes(viewer))
    const { user } = renderApp('/print-profiles', { token: 't' })
    const row = within(await screen.findByRole('table')).getAllByText('Lithophane 0.12 mm')[0].closest('tr')!
    expect(screen.queryByRole('button', { name: 'Add profile' })).not.toBeInTheDocument()
    await user.click(within(row).getByRole('button', { name: /View/ }))
    const form = screen.getByRole('region', { name: 'Edit profile Lithophane 0.12 mm' })
    expect(within(form).queryByRole('button', { name: 'Save profile' })).not.toBeInTheDocument()
    expect(within(form).getByLabelText('Wall loops')).toHaveAttribute('readonly')
    expect(within(screen.getByRole('region', { name: 'Defaults' })).queryByRole('button', { name: 'Save defaults' }))
      .not.toBeInTheDocument()
  })

  it('refuses a common setting typed in Advanced instead of losing one of the two', async () => {
    const { calls } = mockApi(routes(OWNER))
    const { user } = renderApp('/print-profiles', { token: 't' })
    const row = within(await screen.findByRole('table')).getAllByText('Lithophane 0.12 mm')[0].closest('tr')!
    await user.click(within(row).getByRole('button', { name: /Edit/ }))
    const form = screen.getByRole('region', { name: 'Edit profile Lithophane 0.12 mm' })
    await user.click(within(form).getByLabelText('Advanced'))
    await user.paste('\nwall_loops = 5')
    await user.click(within(form).getByRole('button', { name: 'Save profile' }))
    expect(await within(form).findByText('Use the Wall loops field for wall_loops.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('adds a profile with common and advanced settings', async () => {
    const { calls } = mockApi(routes(OWNER, { 'POST /slicer-profiles/': { status: 201, body: FINE } }))
    const { user } = renderApp('/print-profiles', { token: 't' })
    await screen.findByRole('table')
    await user.click(screen.getByRole('button', { name: 'Add profile' }))
    const form = screen.getByRole('region', { name: 'Add profile' })
    await user.type(within(form).getByLabelText('Name'), 'Honeycomb 0.20')
    await user.selectOptions(within(form).getByLabelText('Base preset'), 'process_lithophane.json')
    await user.type(within(form).getByLabelText('Layer height'), '0.2')
    await user.selectOptions(within(form).getByLabelText('Wall generator'), 'arachne')
    await user.click(within(form).getByLabelText('Advanced'))
    await user.paste('bridge_flow = 0.9\ntop_shell_layers = ["4"]')
    await user.click(within(form).getByRole('button', { name: 'Add profile' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'POST')).toBe(true))
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      name: 'Honeycomb 0.20', kind: 'process', base_preset: 'process_lithophane.json', note: '',
      overrides: { layer_height: '0.2', wall_generator: 'arachne', bridge_flow: '0.9', top_shell_layers: ['4'] },
    })
  })

  it('edits a profile: shows its versions, sends every override and shows a refused one', async () => {
    const { calls } = mockApi(routes(OWNER, {
      'PATCH /slicer-profiles/2/': apiError(400, 'validation_error', 'Some inputs are not valid', {
        overrides: { wall_loops: 'wall_loops must be between 0 and 20.', bridge_flow: 'bridge_flow must be a number.' },
      }),
    }))
    const { user } = renderApp('/print-profiles', { token: 't' })
    const row = within(await screen.findByRole('table')).getAllByText('Lithophane 0.12 mm')[0].closest('tr')!
    await user.click(within(row).getByRole('button', { name: /Edit/ }))
    const form = screen.getByRole('region', { name: 'Edit profile Lithophane 0.12 mm' })
    expect(within(form).getByLabelText('Wall loops')).toHaveValue('3')
    expect(within(form).getByLabelText('Advanced')).toHaveValue('bridge_flow = 0.9')
    const versions = await within(form).findByRole('region', { name: 'Versions' })
    expect(within(versions).getAllByRole('listitem')[0]).toHaveTextContent('v2')
    await user.clear(within(form).getByLabelText('Wall loops'))
    await user.type(within(form).getByLabelText('Wall loops'), '30')
    await user.type(within(form).getByLabelText('Note'), 'thicker')
    await user.click(within(form).getByRole('button', { name: 'Save profile' }))
    expect(await within(form).findByText('wall_loops must be between 0 and 20.')).toBeInTheDocument()
    expect(within(form).getByText('bridge_flow must be a number.')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({
      overrides: { wall_loops: '30', bridge_flow: '0.9' }, note: 'thicker',
    })
  })

  it('imports a Bambu Studio preset and lists what was left out', async () => {
    const pending: SlicerImport = {
      id: 9, name: 'My honeycomb', kind: 'process', status: 'pending', failure_reason: '', dropped_keys: [],
      profile: null, created_at: '2026-12-03T10:00:00Z',
    }
    const { calls } = mockApi(routes(OWNER, {
      'POST /slicer-profiles/import/': { status: 202, body: pending },
      'GET /slicer-profile-imports/9/': {
        body: { ...pending, status: 'done', profile: 5, dropped_keys: [{ key: 'made_up', reason: 'The base preset has no such setting.' }] },
      },
    }))
    const { user } = renderApp('/print-profiles', { token: 't' })
    await screen.findByRole('table')
    await user.click(screen.getByRole('button', { name: 'Import from Bambu Studio' }))
    const panel = screen.getByRole('region', { name: 'Import from Bambu Studio' })
    const file = new File([JSON.stringify({ name: 'My honeycomb', inherits: '0.20mm Standard @BBL A1', layer_height: '0.2' })],
      'honeycomb.json', { type: 'application/json' })
    await user.upload(within(panel).getByLabelText('Preset file'), file)
    await waitFor(() => expect(within(panel).getByLabelText('Profile name')).toHaveValue('My honeycomb'))
    await user.click(within(panel).getByRole('button', { name: 'Import' }))
    expect(await within(panel).findByText('made_up', {}, { timeout: 4000 })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      name: 'My honeycomb', kind: 'process',
      preset: { name: 'My honeycomb', inherits: '0.20mm Standard @BBL A1', layer_height: '0.2' },
    })
  })
})

describe('advanced box', () => {
  it('keeps multi-line G-code and odd text through a round trip', () => {
    const overrides = { machine_start_gcode: 'G28\n;layer_num={layer_num}\nM104 S200', note: ' x ', speeds: ['70'] }
    const text = advancedText(overrides, {})
    expect(text.split('\n')).toHaveLength(3)
    expect(parseAdvanced(text)).toEqual({ values: overrides, bad: [] })
  })

  it('reads key = value lines, lists as JSON, and reports lines without a key', () => {
    expect(parseAdvanced('a = 1\n# note\n\nb = ["70", "80"]\nnonsense\n c = x = y ')).toEqual({
      values: { a: '1', b: ['70', '80'], c: 'x = y' },
      bad: ['nonsense'],
    })
  })
})
