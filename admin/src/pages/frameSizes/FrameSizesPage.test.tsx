import { screen, waitFor, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { FrameSize, FrameSizeTest, Product } from '../../api/types'
import { apiError, mockApi, page } from '../../test/api'
import { OWNER, PRODUCTION, renderApp, SUPPORT } from '../../test/render'

const MEDIUM: FrameSize = {
  id: 2, name: 'Medium', style: 'honeycomb', stand_portrait: null, stand_landscape: null, stands: [], offer_problem: null,
  shape: 'rect', art_width_mm: '180.0', art_height_mm: '228.0', frame_width_mm: '12.0',
  allow_portrait: true, allow_landscape: true, addon_name: '', product: 5,
  product_sku: 'HONEYCOMB', process_profile: null, filament_profile: null, white_filament_profile: null, active: true, sort_order: 2,
  orientations: [
    { orient: 'portrait', outer_mm: [204, 252], panels: 1, split: 'h', origin: [-12, -12],
      art_poly: [[0, 0], [180, 0], [180, 228], [0, 228]], outer_poly: [[-12, -12], [192, -12], [192, 240], [-12, 240]] },
    { orient: 'landscape', outer_mm: [252, 204], panels: 1, split: 'v', origin: [-12, -12],
      art_poly: [[0, 0], [228, 0], [228, 180], [0, 180]], outer_poly: [[-12, -12], [240, -12], [240, 192], [-12, 192]] },
  ],
  problem: null, last_test: null,
}
const LARGE: FrameSize = {
  ...MEDIUM, id: 3, name: 'Large', art_width_mm: '228.0', art_height_mm: '285.0', allow_landscape: false,
  orientations: [
    { orient: 'portrait', outer_mm: [252, 309], panels: 2, split: 'h', origin: [-12, -12],
      art_poly: [[0, 0], [228, 0], [228, 285], [0, 285]], outer_poly: [[-12, -12], [240, -12], [240, 297], [-12, 297]] },
  ],
  sort_order: 3,
}
const HUGE: FrameSize = { ...MEDIUM, id: 4, name: 'Huge', orientations: [], problem: 'Too big for the A1', active: false }
const HONEYCOMB: Product = {
  id: 5, sku: 'HONEYCOMB', name: 'Honeycomb wall art', category: 'honeycomb', tracking_level: 'unit',
  base_price: '0.00', reorder_level: 0, active: true,
}
const LITHO: Product = { ...HONEYCOMB, id: 7, sku: 'LITHO', name: 'Lithophane', category: 'lithophane' }
const PRICED: FrameSizeTest = {
  token: 't1', status: 'priced', orient: 'portrait', est_price: '1199.00', final_price: '1249.00', final_minutes: 250,
  final_grams: '88.40', slice_profiles: [{ kind: 'process', name: 'Honeycomb', number: 2 }], zip_url: '/media/z.zip',
  failure_reason: '', created_at: '2026-12-04T10:00:00Z',
}

afterEach(() => vi.unstubAllGlobals())

function routes(me: object, extra = {}) {
  return {
    'GET /me/': { body: me },
    'GET /honeycomb/frame-sizes/': { body: page([MEDIUM, LARGE, HUGE]) },
    'GET /honeycomb/frame-sizes/2/': { body: MEDIUM },
    'GET /products/': { body: page([HONEYCOMB, LITHO]) },
    'GET /slicer-profiles/': { body: [] },
    ...extra,
  }
}

describe('frame sizes page', () => {
  it('marks the frames of a product the store does not sell as researching', async () => {
    mockApi(routes(OWNER, {
      'GET /honeycomb/frame-sizes/': { body: page([{ ...MEDIUM, on_sale: false }, { ...LARGE, style: 'line', on_sale: true }]) },
    }))
    renderApp('/frame-sizes', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Frame sizes' })
    expect(within(table).getAllByText('Researching')).toHaveLength(1)
    expect(within(table).getByText('Researching').closest('tr')).toHaveTextContent('Medium')
  })

  it('lists the frames with a drawing per orientation, the two-panel ones and the unprintable ones', async () => {
    mockApi(routes(OWNER))
    renderApp('/frame-sizes', { token: 't' })
    const medium = (await screen.findByText('Medium')).closest('tr')!
    expect(within(medium).getByText('180 × 228 mm')).toBeInTheDocument()
    expect(within(medium).getByRole('img', { name: 'Medium, portrait: 204 × 252 mm' })).toBeInTheDocument()
    expect(within(medium).getByRole('img', { name: 'Medium, landscape: 252 × 204 mm' })).toBeInTheDocument()
    const large = screen.getByText('Large').closest('tr')!
    expect(within(large).getByRole('img', { name: 'Large, portrait: 252 × 309 mm, two panels' })).toBeInTheDocument()
    const huge = screen.getByText('Huge').closest('tr')!
    expect(within(huge).getByText('Cannot print: Too big for the A1')).toBeInTheDocument()
    expect(within(huge).getByText('Inactive')).toBeInTheDocument()
  })

  it('adds a frame, offering only honeycomb products', async () => {
    let sizes = [MEDIUM]
    const { calls } = mockApi(
      routes(OWNER, {
        'GET /honeycomb/frame-sizes/': () => ({ body: page(sizes) }),
        'POST /honeycomb/frame-sizes/': (call: { body: unknown }) => {
          const created = { ...MEDIUM, ...(call.body as object), id: 9 } as FrameSize
          sizes = [...sizes, created]
          return { status: 201, body: created }
        },
      }),
    )
    const { user } = renderApp('/frame-sizes', { token: 't' })
    await screen.findByText('Medium')
    await user.click(screen.getByRole('button', { name: 'Add frame size' }))
    const form = screen.getByRole('region', { name: 'Add frame size' })
    const picker = within(form).getByLabelText('Sold as')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual([
      'Choose…', 'HONEYCOMB Honeycomb wall art',
    ])
    await user.type(within(form).getByLabelText('Name'), ' Small hex ')
    await user.selectOptions(within(form).getByLabelText('Shape'), 'hexagon')
    await user.type(within(form).getByLabelText('Picture width (mm)'), '150')
    await user.type(within(form).getByLabelText('Picture height (mm)'), '170')
    await user.click(within(form).getByLabelText('Landscape'))
    await user.selectOptions(picker, '5')
    await user.click(within(form).getByRole('button', { name: 'Add frame size' }))
    expect(await screen.findByText('Small hex')).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({
      name: 'Small hex', style: 'honeycomb', shape: 'hexagon', art_width_mm: '150', art_height_mm: '170', frame_width_mm: '12.0',
      addon_name: '', product: 5, sort_order: '0', allow_portrait: true,
      allow_landscape: false, active: true,
    })
  })

  it('gives a two-colour frame its own white filament', async () => {
    const white = { id: 21, name: 'Matte white PLA', kind: 'filament' as const, base_preset: 'filament_pla_matte.json',
      active: true, current: null, updated_at: '2026-12-05T10:00:00Z' }
    const line = { ...MEDIUM, style: 'line' as const }
    const { calls } = mockApi(routes(OWNER, {
      'GET /honeycomb/frame-sizes/': { body: page([line]) },
      'GET /slicer-profiles/': { body: [white] },
      'PATCH /honeycomb/frame-sizes/2/': (call: { body: unknown }) => ({ body: { ...line, ...(call.body as object) } }),
    }))
    const { user } = renderApp('/frame-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: /^Edit frame Medium/ }))
    const form = screen.getByRole('region', { name: /^Edit frame Medium/ })
    const picker = within(form).getByLabelText('White filament (two colours)')
    expect(within(picker).getAllByRole('option').map((o) => o.textContent)).toEqual(['Honeycomb default', 'Matte white PLA'])
    await user.selectOptions(picker, '21')
    await user.click(within(form).getByRole('button', { name: /Save/ }))
    await waitFor(() => expect(calls.find((c) => c.method === 'PATCH')?.body).toEqual({ white_filament_profile: 21 }))
  })

  it('makes the desk stand products, links them, shows why a frame is not offered and filters by product', async () => {
    const noWhite = { ...MEDIUM, id: 7, name: 'Small', style: 'line' as const,
      offer_problem: 'Choose a white filament profile: this frame prints in two colours.' }
    const duo = { ...MEDIUM, id: 8, name: 'Medium', style: 'duo' as const }
    const stands = [{ orient: 'portrait' as const, product: 31, sku: 'STAND-2-P', name: 'Desk stand – Medium', has_stl: false },
      { orient: 'landscape' as const, product: 32, sku: 'STAND-2-L', name: 'Desk stand – Medium L', has_stl: true }]
    const { calls } = mockApi(routes(OWNER, {
      'GET /honeycomb/frame-sizes/': { body: page([MEDIUM, noWhite, duo]) },
      'POST /honeycomb/frame-sizes/2/make-stands/': { status: 201, body: { ...MEDIUM, stands, made: ['STAND-2-P', 'STAND-2-L'] } },
    }))
    const { user } = renderApp('/frame-sizes', { token: 't' })
    const row = (await screen.findByText('Small')).closest('tr')!
    expect(within(row).getByText(/Not offered: Choose a white filament/)).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Show'), 'duo')
    expect(screen.queryByText('Small')).not.toBeInTheDocument()
    expect(screen.getByRole('cell', { name: 'Black & white' })).toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Show'), '')
    await user.click(screen.getAllByRole('button', { name: /^Edit frame Medium/ })[0])
    const section = screen.getByRole('region', { name: 'Desk stands' })
    expect(within(section).getByText('No stand yet.')).toBeInTheDocument()
    await user.click(within(section).getByRole('button', { name: 'Make the stand products' }))
    expect(await within(section).findByRole('link', { name: 'STAND-2-P Desk stand – Medium' }))
      .toHaveAttribute('href', '/products/31')
    expect(within(section).getByText(/STL being made/)).toBeInTheDocument()
    // the portrait stand has no STL yet: the button stays, to build it again if its build failed
    expect(within(section).getByRole('button', { name: 'Make the stand products' })).toBeInTheDocument()
    expect(calls.some((c) => c.path === '/honeycomb/frame-sizes/2/make-stands/')).toBe(true)
  })

  it('copies a frame to another product and opens the copy', async () => {
    const copy = { ...MEDIUM, id: 12, style: 'duo' as const, name: 'Medium B&W' }
    const { calls } = mockApi(routes(OWNER, {
      'POST /honeycomb/frame-sizes/2/copy/': { status: 201,
        body: { ...copy, skipped_bom_lines: ['Wall hook (inactive component)'] } },
    }))
    const { user } = renderApp('/frame-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: /^Copy frame Medium/ }))
    const panel = screen.getByRole('region', { name: 'Copy frame Medium' })
    const forWhat = within(panel).getByLabelText('For')
    expect(within(forWhat).getAllByRole('option').map((o) => o.textContent)).toEqual(['Black & white', 'Line art'])
    await user.clear(within(panel).getByLabelText('Name'))
    await user.type(within(panel).getByLabelText('Name'), 'Medium B&W')
    await user.click(within(panel).getByRole('button', { name: 'Copy frame' }))
    expect(await screen.findByRole('region', { name: 'Edit frame Medium B&W' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ style: 'duo', name: 'Medium B&W' })
    expect(screen.getByRole('status')).toHaveTextContent('Copied without: Wall hook (inactive component).')
  })

  it('needs an orientation, and shows the printer check the API refuses with', async () => {
    const { calls } = mockApi(
      routes(OWNER, {
        'PATCH /honeycomb/frame-sizes/2/': apiError(400, 'validation_error', 'Check the fields', {
          art_width_mm: ['Too wide for the A1'],
        }),
      }),
    )
    const { user } = renderApp('/frame-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: /^Edit frame Medium/ }))
    const form = screen.getByRole('region', { name: /^Edit frame Medium/ })
    await user.click(within(form).getByLabelText('Portrait'))
    await user.click(within(form).getByLabelText('Landscape'))
    await user.click(within(form).getByRole('button', { name: 'Save frame' }))
    expect(within(form).getByText('Offer at least one orientation.')).toBeInTheDocument()
    expect(calls.some((c) => c.method === 'PATCH')).toBe(false)
    await user.click(within(form).getByLabelText('Portrait'))
    const width = within(form).getByLabelText('Picture width (mm)')
    await user.clear(width)
    await user.type(width, '400')
    await user.click(within(form).getByRole('button', { name: 'Save frame' }))
    expect(await within(form).findByText('Too wide for the A1')).toBeInTheDocument()
    // only what changed is sent
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ art_width_mm: '400', allow_landscape: false })
  })

  it('runs a test slice and shows the price, time, profiles and zip', async () => {
    let test: FrameSizeTest | null = null
    mockApi(
      routes(OWNER, {
        'GET /honeycomb/frame-sizes/2/': () => ({ body: { ...MEDIUM, last_test: test } }),
        'POST /honeycomb/frame-sizes/2/test-slice/': () => {
          test = PRICED
          return { status: 202, body: { token: 't1', status: 'pricing' } }
        },
      }),
    )
    const { user } = renderApp('/frame-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: /^Edit frame Medium/ }))
    const panel = screen.getByRole('region', { name: 'Test slice' })
    await user.click(within(panel).getByRole('button', { name: 'Test slice' }))
    expect(await within(panel).findByText('₹1,249.00', {}, { timeout: 6000 })).toBeInTheDocument()
    expect(within(panel).getByText('4 h 10 min')).toBeInTheDocument()
    expect(within(panel).getByText('Honeycomb v2')).toBeInTheDocument()
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign })
    await user.click(within(panel).getByRole('button', { name: 'Download the STL zip' }))
    await vi.waitFor(() => expect(assign).toHaveBeenCalledWith('/media/z.zip'))
  })

  it('shows a test slice that failed to price (back to ready with a reason) and allows another', async () => {
    mockApi(
      routes(OWNER, {
        'GET /honeycomb/frame-sizes/2/': {
          body: { ...MEDIUM, last_test: { ...PRICED, status: 'ready', failure_reason: 'The slicer crashed' } },
        },
      }),
    )
    const { user } = renderApp('/frame-sizes', { token: 't' })
    await user.click(await screen.findByRole('button', { name: /^Edit frame Medium/ }))
    const panel = screen.getByRole('region', { name: 'Test slice' })
    expect(await within(panel).findByText('The test slice failed: The slicer crashed')).toBeInTheDocument()
    expect(within(panel).getByRole('button', { name: 'Test slice' })).toBeEnabled()
  })

  it('lets Production add and edit frames', async () => {
    mockApi(routes(PRODUCTION))
    renderApp('/frame-sizes', { token: 't' })
    expect(await screen.findByRole('button', { name: /^Edit frame Medium/ })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add frame size' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Frame sizes' }))
      .toBeInTheDocument()
  })

  it('keeps Support out', async () => {
    mockApi(routes(SUPPORT))
    renderApp('/frame-sizes', { token: 't' })
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Main' })).queryByRole('link', { name: 'Frame sizes' }))
      .not.toBeInTheDocument()
  })
})
