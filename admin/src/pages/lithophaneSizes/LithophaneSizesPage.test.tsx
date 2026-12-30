import { screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { LithophaneSize, Product, SlicerProfile } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, renderApp, SUPPORT } from '../../test/render'

const A5: LithophaneSize = {
  id: 1, name: '15 x 20 cm', width_mm: '150.0', height_mm: '200.0', orientation: 'portrait',
  min_thickness_mm: '0.80', max_thickness_mm: '3.00', border_mm: '3.0', addon_name: 'Wooden stand',
  product: 7, product_sku: 'LITHO-A5', active: true, sort_order: 2, components_cost: '150.00',
}
const SMALL: LithophaneSize = {
  ...A5, id: 2, name: '10 x 10 cm', width_mm: '100.0', height_mm: '100.0', orientation: 'square', addon_name: '',
  active: false, sort_order: 1,
}
const LITHO: Product = {
  id: 7, sku: 'LITHO-A5', name: 'Lithophane', category: 'lithophane', tracking_level: 'unit', base_price: '0.00',
  reorder_level: 0, active: true,
}
const DINO: Product = { ...LITHO, id: 8, sku: 'DINO-01', name: 'Dino', category: 'decor', tracking_level: 'batch' }
const OLD_LITHO: Product = { ...LITHO, id: 9, sku: 'LITHO-OLD', active: false }

function routes(me: object, extra = {}) {
  return {
    'GET /me/': { body: me },
    'GET /lithophane-sizes/': { body: page([SMALL, A5]) },
    'GET /products/': { body: page([LITHO, DINO, OLD_LITHO]) },
    ...extra,
  }
}

describe('lithophane sizes page', () => {
  it('lists the sizes in store order and marks the inactive ones', async () => {
    mockApi(routes(OWNER))
    renderApp('/lithophane-sizes', { token: 't' })
    const small = (await screen.findByText('10 x 10 cm')).closest('tr')!
    expect(within(small).getByText('Inactive')).toBeInTheDocument()
    const a5 = screen.getByText('15 x 20 cm').closest('tr')!
    expect(within(a5).getByText('150 × 200 mm')).toBeInTheDocument()
    expect(within(a5).getByText('Wooden stand')).toBeInTheDocument()
    expect(within(a5).getByText('₹150.00')).toBeInTheDocument() // the parts cost (#318)
    expect(within(a5).queryByText('Inactive')).not.toBeInTheDocument()
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows.map((r) => within(r).getAllByRole('cell')[0].textContent)).toEqual(['10 x 10 cmInactive', '15 x 20 cm'])
  })

  it('marks an active size as researching while the store does not sell it', async () => {
    mockApi(routes(OWNER, { 'GET /lithophane-sizes/': { body: page([{ ...SMALL, on_sale: false }, { ...A5, on_sale: false }]) } }))
    renderApp('/lithophane-sizes', { token: 't' })
    const a5 = (await screen.findByText('15 x 20 cm')).closest('tr')!
    expect(within(a5).getByText('Researching')).toBeInTheDocument()
    const small = screen.getByText('10 x 10 cm').closest('tr')!
    expect(within(small).queryByText('Researching')).not.toBeInTheDocument() // inactive says enough
  })

  it('adds a size, offering only active unit-tracked lithophane products', async () => {
    let sizes = [A5]
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /lithophane-sizes/': () => ({ body: page(sizes) }),
        'POST /lithophane-sizes/': (call: { body: unknown }) => {
          const created = { ...A5, ...(call.body as object), id: 3, product_sku: 'LITHO-A5' } as LithophaneSize
          sizes = [...sizes, created]
          return { status: 201, body: created }
        },
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await screen.findByText('15 x 20 cm')
    await user.click(screen.getByRole('button', { name: 'Add size' }))
    const form = screen.getByRole('region', { name: 'Add size' })
    const picker = within(form).getByLabelText('Product')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual(['Choose…', 'LITHO-A5 Lithophane'])
    await user.type(within(form).getByLabelText('Name'), ' 20 x 25 cm ')
    await user.type(within(form).getByLabelText('Width (mm)'), '200')
    await user.type(within(form).getByLabelText('Height (mm)'), '250')
    await user.selectOptions(picker, '7')
    await user.click(within(form).getByRole('button', { name: 'Add size' }))
    expect(await screen.findByText('20 x 25 cm')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      name: '20 x 25 cm', width_mm: '200', height_mm: '250', min_thickness_mm: '0.80', max_thickness_mm: '3.00',
      border_mm: '3.0', addon_name: '', product: 7, sort_order: '0', active: true,
    })
  })

  it('checks thickness and border in the form before sending', async () => {
    const { calls } = mockApi(routes(OWNER))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    const max = within(form).getByLabelText('Thickest (mm)')
    await user.clear(max)
    await user.type(max, '0.5')
    const border = within(form).getByLabelText('Border (mm)')
    await user.clear(border)
    await user.type(border, '80')
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    expect(within(form).getByText('More than the minimum thickness.')).toBeInTheDocument()
    expect(within(form).getByText('The border must leave room for the picture.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
  })

  it('deactivates a size with PATCH and reloads the list', async () => {
    let sizes = [SMALL, A5]
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /lithophane-sizes/': () => ({ body: page(sizes) }),
        'PATCH /lithophane-sizes/1/': () => {
          sizes = [SMALL, { ...A5, active: false }]
          return { body: sizes[1] }
        },
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    await user.click(within(form).getByLabelText('Active'))
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    await screen.findByRole('button', { name: 'Add size' }) // the form closed
    const a5 = screen.getByText('15 x 20 cm').closest('tr')!
    expect(within(a5).getByText('Inactive')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ active: false }) // only what changed
  })

  it('keeps showing an inactive product the size already uses', async () => {
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /lithophane-sizes/': { body: page([{ ...A5, product: 9, product_sku: 'LITHO-OLD' }]) },
        'PATCH /lithophane-sizes/1/': { body: A5 },
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    const picker = within(form).getByLabelText('Product') as HTMLSelectElement
    expect(picker.value).toBe('9')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Choose…', 'LITHO-A5 Lithophane', 'LITHO-OLD Lithophane (inactive)',
    ])
    expect(within(form).queryByLabelText('Add-on price (₹)')).not.toBeInTheDocument() // a bill-of-materials line now
    const addon = within(form).getByLabelText('Add-on')
    await user.clear(addon)
    await user.type(addon, 'Oak stand')
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    await screen.findByRole('button', { name: 'Add size' })
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ addon_name: 'Oak stand' }) // the product is left alone
  })

  it('checks the 256 mm limit before sending', async () => {
    const { calls } = mockApi(routes(OWNER))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Add size' }))
    const form = screen.getByRole('region', { name: 'Add size' })
    await user.type(within(form).getByLabelText('Name'), 'Huge')
    await user.type(within(form).getByLabelText('Width (mm)'), '300')
    await user.type(within(form).getByLabelText('Height (mm)'), '0')
    await user.selectOptions(within(form).getByLabelText('Product'), '7')
    await user.click(within(form).getByRole('button', { name: 'Add size' }))
    expect(within(form).getAllByText('Between 0 and 256 mm.')).toHaveLength(2)
    expect(calls.some((c) => c.method === 'POST')).toBe(false)
  })

  it('shows the API field errors under the fields', async () => {
    mockApi(
      routes(OWNER, {
        'PATCH /lithophane-sizes/1/': apiError(400, 'duplicate_name', 'A size called 10 x 10 cm already exists.', {
          name: ['A size with this name already exists (any case).'],
        }),
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    const name = within(form).getByLabelText('Name')
    await user.clear(name)
    await user.type(name, '10 x 10 cm')
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    expect(await within(form).findByText('A size with this name already exists (any case).')).toBeInTheDocument()
  })

  it('lets the Production Manager read but not add or edit', async () => {
    const { calls } = mockApi(routes(PRODUCTION))
    renderApp('/lithophane-sizes', { token: 't' })
    await screen.findByText('15 x 20 cm')
    expect(screen.queryByRole('button', { name: 'Add size' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Edit size/ })).not.toBeInTheDocument()
    expect(calls.some((c) => c.path.startsWith('/products/'))).toBe(false)
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Lithophane sizes' }))
      .toBeInTheDocument()
  })

  it('is hidden from Support', async () => {
    mockApi(routes(SUPPORT))
    renderApp('/lithophane-sizes', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).queryByRole('link', { name: 'Lithophane sizes' }))
      .not.toBeInTheDocument()
  })

  it('runs a test slice and shows the price when it is ready', async () => {
    let size: LithophaneSize = { ...A5, last_test: null }
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /lithophane-sizes/': () => ({ body: page([SMALL, size]) }),
        'POST /lithophane-sizes/1/test-slice/': () => {
          size = {
            ...A5,
            last_test: {
              token: 't-1', status: 'ready', est_price: '899.00', final_grams: '41.20', final_minutes: 275,
              final_price: '949.00', sliced_3mf_url: '/media/store/quotes/t-1/checked/sliced.gcode.3mf?token=x',
              failure_reason: '', created_at: '2026-12-01T10:00:00Z',
              price_steps: { filament: '37.08', electricity: '3.67', profit: '100.00', suggested_price: '949.00' },
            },
          }
          return { status: 202, body: { token: 't-1', status: 'slicing' } }
        },
        'GET /lithophane-sizes/1/': () => ({ body: size }),
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const panel = screen.getByRole('region', { name: 'Test slice' })
    await user.click(within(panel).getByRole('button', { name: 'Test slice' }))
    expect(within(panel).getByRole('button', { name: /Slicing/ })).toBeDisabled()
    expect(await within(panel).findByText('₹949.00', {}, { timeout: 6000 })).toBeInTheDocument()
    expect(within(panel).getByText('4 h 35 min')).toBeInTheDocument()
    expect(within(panel).getByText('41.20 g')).toBeInTheDocument()
    expect(within(panel).getByRole('link', { name: 'Download .3mf' })).toHaveAttribute('href', expect.stringContaining('sliced'))
    expect(within(panel).getByText('Filament')).toBeInTheDocument()
    expect(within(panel).getByText('₹37.08')).toBeInTheDocument()
    expect(within(panel).getByText('Profit (%, at least the minimum)')).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  }, 10000)

  it('chooses a print profile for the size, offering active profiles of that kind', async () => {
    const profile = (id: number, name: string, kind: SlicerProfile['kind'], active = true): SlicerProfile => ({
      id, name, kind, base_preset: `${kind}.json`, active, current: null, updated_at: '2026-12-03T10:00:00Z',
    })
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /slicer-profiles/': {
          body: [profile(2, 'Lithophane 0.12 mm', 'process'), profile(4, 'Lithophane 0.08 mm', 'process'),
            profile(5, 'Old fine', 'process', false), profile(3, 'PLA Basic', 'filament')],
        },
        'PATCH /lithophane-sizes/1/': { body: { ...A5, process_profile: 4 } },
      }),
    )
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const form = screen.getByRole('region', { name: 'Edit size 15 x 20 cm' })
    const picker = within(form).getByLabelText('Process profile')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Lithophane default', 'Lithophane 0.12 mm', 'Lithophane 0.08 mm',
    ])
    await user.selectOptions(picker, '4')
    await user.click(within(form).getByRole('button', { name: 'Save size' }))
    await screen.findByRole('button', { name: 'Add size' })
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ process_profile: 4 })
  })

  it('hides the profile pickers from someone who cannot see profiles', async () => {
    const owner = { ...OWNER, permissions: OWNER.permissions.filter((p) => !p.includes('slicerprofile')) }
    mockApi(routes(owner))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    expect(screen.queryByLabelText('Process profile')).not.toBeInTheDocument()
  })

  it('shows the profile versions of a test slice and the test before it', async () => {
    const used = (number: number) => [
      { kind: 'process' as const, profile: 2, name: 'Lithophane 0.12 mm', number },
      { kind: 'filament' as const, profile: 3, name: 'PLA Basic', number: 1 },
    ]
    const tested: LithophaneSize = {
      ...A5,
      last_test: {
        token: 't-3', status: 'ready', est_price: '899.00', final_grams: '44.00', final_minutes: 290,
        final_price: '999.00', sliced_3mf_url: null, failure_reason: '', created_at: '2026-12-02T10:00:00Z',
        slice_profiles: used(2),
        previous: {
          status: 'ready', final_grams: '40.00', final_minutes: 260, final_price: '949.00', slice_profiles: used(1),
          created_at: '2026-12-01T10:00:00Z',
        },
      },
    }
    mockApi(routes(OWNER, { 'GET /lithophane-sizes/': { body: page([SMALL, tested]) }, 'GET /slicer-profiles/': { body: [] } }))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const panel = screen.getByRole('region', { name: 'Test slice' })
    expect(within(panel).getByText('Lithophane 0.12 mm v2, PLA Basic v1')).toBeInTheDocument()
    const before = within(panel).getByText('Before').nextElementSibling!
    expect(before).toHaveTextContent('₹949.00 · 4 h 20 min · 40.00 g (Lithophane 0.12 mm v1 → v2)')
  })

  it('shows why a test slice failed', async () => {
    const failed: LithophaneSize = {
      ...A5,
      last_test: {
        token: 't-2', status: 'failed', est_price: '899.00', final_grams: null, final_minutes: null, final_price: null,
        sliced_3mf_url: null, failure_reason: 'The slicer stopped with code 239', created_at: '2026-12-01T10:00:00Z',
      },
    }
    mockApi(routes(OWNER, { 'GET /lithophane-sizes/': { body: page([SMALL, failed]) } }))
    const { user } = renderApp('/lithophane-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'Edit size 15 x 20 cm' }))
    const panel = screen.getByRole('region', { name: 'Test slice' })
    expect(within(panel).getByText(/The slicer stopped with code 239/)).toBeInTheDocument()
  })
})
