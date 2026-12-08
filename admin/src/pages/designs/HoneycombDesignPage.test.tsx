import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { HoneycombDesign, HoneycombDesignPrice } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, renderApp } from '../../test/render'
import { loadPrepared } from '../../honeycomb/loadPrepared'

// the prepared artwork: a small grey picture with ink, standing in for the PNG the server prepared (#368)
vi.mock('../../honeycomb/loadPrepared', () => ({
  loadPrepared: vi.fn(async () => ({
    w: 20, h: 24, L: new Float32Array(480).fill(0.4), A: new Uint8Array(480).fill(1), I: new Uint8Array(480).fill(200),
  })),
}))

const RECT = (w: number, h: number) => ({
  art: [w, h], art_poly: [[0, 0], [w, 0], [w, h], [0, h]],
  outer_poly: [[-12, -12], [w + 12, -12], [w + 12, h + 12], [-12, h + 12]], origin: [-12, -12],
  outer: [w + 24, h + 24], panels: 1, split: 'v',
})
const ENGINE = {
  detail_cell: { 1: 4.5, 2: 4, 3: 3.5, 4: 3, 5: 2.75 },
  defaults: { style: 'honeycomb', orient: 'portrait', detail: 4, brightness: 0.12, contrast: 1.5, zoom: 1, panx: 0,
    pany: 0, lines: 0.7, weight: 0.1, mesh: 4.5, dark: 0.36 },
  limits: { detail: [1, 5], brightness: [-0.4, 0.4], contrast: [0.8, 2.2], zoom: [1, 2.5], panx: [-1, 1], pany: [-1, 1],
    lines: [0, 1], weight: [0, 0.6], mesh: [3.5, 6], dark: [0.15, 0.6] },
  min_wall: 0.4, bg_wall: 0.45, gamma: 0.75, dark_exp: 1.5, lattice_t: 2.5, frame_t: 6, line_step: 0.25, line_grow: 0.4,
  line_min_area: 1, line_t: 1.6, duo_wall: 0.5, duo_bg_wall: 0.5, duo_solid_t: 0.08, duo_ink: 150, cap_t: 0.8,
}
const OPTIONS = {
  frames: [{ id: 1, name: 'Small', shape: 'rect', orientations: [{ orient: 'portrait', ...RECT(60, 80) }] },
    { id: 2, name: 'Wide', shape: 'rect', orientations: [{ orient: 'landscape', ...RECT(80, 60) }] }],
  engine: ENGINE,
}

const LOTUS: HoneycombDesign = {
  id: 4, name: 'Lotus', description: 'A soft lotus.', orient: 'portrait', settings: {}, status: 'ready',
  failure_reason: '', published: false, featured: false, sort: 0, active: true,
  art_url: 'https://files.test/art.jpg', prepared_url: 'https://files.test/prepared.png',
  created_at: '2026-12-05T10:00:00Z', updated_at: '2026-12-05T10:00:00Z',
}
const SMALL: HoneycombDesignPrice = {
  frame: { id: 1, name: 'Small', shape: 'rect', offered: true }, status: 'priced', suggested_price: '1899.00',
  price_override: null, price: '1899.00', zip_url: 'https://files.test/parts.zip', failure_reason: '',
  stock: null, stand: null,
}
const LARGE: HoneycombDesignPrice = {
  frame: { id: 3, name: 'Large', shape: 'rect', offered: true }, status: 'failed', suggested_price: null,
  price_override: null, price: null, zip_url: null, failure_reason: 'slice: no profile',
  stock: null, stand: null,
}

/** Orders and the honeycomb designs, no lithophane products: a custom role the Owner made for the store's art. */
const HONEY_ONLY = {
  id: 6, username: 'art', role: 'Custom',
  permissions: ['sales.view_salesorder', 'honeycomb.view_honeycombdesign', 'honeycomb.add_honeycombdesign',
    'honeycomb.change_honeycombdesign'],
}
const HONEY_VIEWER = { id: 7, username: 'look', role: 'Custom',
  permissions: ['sales.view_salesorder', 'honeycomb.view_honeycombdesign'] }

function routes(design: HoneycombDesign, prices: HoneycombDesignPrice[], extra = {}) {
  return {
    'GET /me/': { body: OWNER },
    [`GET /honeycomb/designs/${design.id}/`]: { body: design },
    [`GET /honeycomb/designs/${design.id}/prices/`]: { body: prices },
    'GET /store/honeycomb/options/': { body: OPTIONS },
    ...extra,
  }
}

describe('ready-made honeycomb designs', () => {
  it('has its own tab with a link, and lists the honeycomb designs', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /honeycomb/designs/': { body: page([LOTUS]) } })
    renderApp('/designs?kind=honeycomb', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Honeycomb designs' })
    const tabs = screen.getByRole('navigation', { name: 'Product line' })
    expect(within(tabs).getByRole('link', { name: 'Honeycomb' })).toHaveAttribute('aria-current', 'page')
    expect(within(tabs).getByRole('link', { name: 'Lithophane' })).toHaveAttribute('href', '/designs?kind=lithophane')
    expect(within(table).getByRole('link', { name: 'Lotus' })).toHaveAttribute('href', '/designs/honeycomb/4')
    expect(within(table).getByRole('link', { name: 'Lotus' }).closest('tr')).toHaveTextContent('ready')
  })

  it('shows only the honeycomb tab, and the menu item, to a user with only the honeycomb designs', async () => {
    mockApi({ 'GET /me/': { body: HONEY_ONLY }, 'GET /honeycomb/designs/': { body: page([]) } })
    renderApp('/designs', { token: 't' })
    expect(await screen.findByRole('table', { name: 'Honeycomb designs' })).toBeInTheDocument()
    expect(within(screen.getByRole('navigation', { name: 'Product line' })).getAllByRole('link')).toHaveLength(1)
    expect(within(screen.getByRole('navigation', { name: 'Main' })).getByRole('link', { name: 'Ready-made designs' }))
      .toBeInTheDocument()
  })

  it('creates a design and opens it', async () => {
    const made = { ...LOTUS, id: 9, name: 'Peacock', status: 'no_art' as const, art_url: null, prepared_url: null }
    const { calls } = mockApi({
      'GET /me/': { body: OWNER },
      'GET /honeycomb/designs/': { body: page([]) },
      'POST /honeycomb/designs/': { status: 201, body: made },
      'GET /honeycomb/designs/9/': { body: made },
      'GET /honeycomb/designs/9/prices/': { body: [] },
    })
    const { user } = renderApp('/designs?kind=honeycomb', { token: 't' })
    await user.click(await screen.findByRole('button', { name: 'New design' }))
    await user.type(screen.getByLabelText('Name'), 'Peacock')
    await user.selectOptions(screen.getByLabelText('Orientation'), 'landscape')
    await user.click(screen.getByRole('button', { name: 'Create design' }))
    expect(await screen.findByRole('heading', { level: 1, name: 'Peacock' })).toBeInTheDocument()
    expect(calls.find((c) => c.method === 'POST')!.body).toEqual({ name: 'Peacock', description: '', orient: 'landscape' })
    expect(screen.getByText('No artwork yet.')).toBeInTheDocument()
  })

  it('uploads artwork in two steps and follows the preparing until priced', async () => {
    let design: HoneycombDesign = { ...LOTUS, status: 'no_art', art_url: null, prepared_url: null }
    let prices: HoneycombDesignPrice[] = []
    let reads = 0
    const { calls } = mockApi(routes(LOTUS, [], {
      'GET /honeycomb/designs/4/': () => {
        reads += 1
        if (design.status === 'preparing' && reads > 3) {
          design = { ...LOTUS }
          prices = [SMALL]
        }
        return { body: design }
      },
      'GET /honeycomb/designs/4/prices/': () => ({ body: prices }),
      'POST /honeycomb/designs/4/art/': { body: { ...design, upload_url: '/media/hc/art.jpg?token=p' } },
      'PUT /media/hc/art.jpg': { status: 200 },
      'POST /honeycomb/designs/4/art/confirm/': () => {
        design = { ...design, status: 'preparing', art_url: 'https://files.test/art.jpg' }
        return { status: 202, body: design }
      },
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const picker = await screen.findByLabelText('New artwork')
    await user.upload(picker, new File(['art'], 'lotus.jpg', { type: 'image/jpeg' }))
    await user.click(screen.getByRole('button', { name: 'Upload artwork' }))
    expect(await screen.findByText('Artwork uploaded. It is prepared, then priced in every frame.')).toBeInTheDocument()
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual(expect.arrayContaining([
      'POST /honeycomb/designs/4/art/', 'POST /honeycomb/designs/4/art/confirm/']))
    const table = await screen.findByRole('table', { name: 'Design prices' })
    expect(await within(table).findByText('Small', {}, { timeout: 12000 })).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText(/Preparing the artwork/)).not.toBeInTheDocument(), { timeout: 12000 })
  }, 20000)

  it('shows each frame with its price or why it failed, and saves an own price', async () => {
    // the server keeps the own price: the page reads the prices again after saving (#304)
    let prices = [SMALL, LARGE]
    const { calls } = mockApi(routes(LOTUS, [], {
      'GET /honeycomb/designs/4/prices/': () => ({ body: prices }),
      'PATCH /honeycomb/designs/4/prices/': (c: Call) => {
        prices = [{ ...SMALL, price_override: (c.body as { price_override: string }).price_override, price: '1499.00' }, LARGE]
        return { body: prices }
      },
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Design prices' })
    expect(within(table).getByText('Large').closest('tr')).toHaveTextContent('slice: no profile')
    await user.type(within(table).getByLabelText('Own price in Small'), '1499')
    await user.click(within(within(table).getByText('Small').closest('tr')!).getByRole('button', { name: 'Save' }))
    await waitFor(() => expect(within(table).getByText('Small').closest('tr')).toHaveTextContent('1,499'))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ frame: 1, price_override: '1499' })
  })

  it('shows why it cannot go on sale yet', async () => {
    mockApi(routes(LOTUS, [LARGE], {
      'PATCH /honeycomb/designs/4/': apiError(400, 'design_not_ready', 'The design is not priced at any frame yet.',
        { published: ['Wait until it is prepared and priced at a frame.'] }),
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    await user.click(await screen.findByRole('checkbox', { name: 'On sale in the store' }))
    expect(await screen.findByText(/not priced at any frame/)).toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'Show on the store home page (Trending)' })).toBeDisabled()
  })

  it('puts it on sale and on the home page', async () => {
    let design = { ...LOTUS }
    const { calls } = mockApi(routes(LOTUS, [SMALL], {
      'GET /honeycomb/designs/4/': () => ({ body: design }),
      'PATCH /honeycomb/designs/4/': (c: Call) => {
        design = { ...design, ...(c.body as object) }
        return { body: design }
      },
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    await user.click(await screen.findByRole('checkbox', { name: 'On sale in the store' }))
    const home = screen.getByRole('checkbox', { name: 'Show on the store home page (Trending)' })
    await waitFor(() => expect(home).toBeEnabled())
    await user.click(home)
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH').map((c) => c.body))
      .toEqual([{ published: true }, { featured: true }]))
  })

  it('stops reading again once nothing is being prepared or priced', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const { calls } = mockApi(routes(LOTUS, [SMALL]))
      renderApp('/designs/honeycomb/4', { token: 't' })
      await screen.findByRole('table', { name: 'Design prices' })
      const before = calls.filter((c) => c.path === '/honeycomb/designs/4/').length
      await vi.advanceTimersByTimeAsync(10000)
      expect(calls.filter((c) => c.path === '/honeycomb/designs/4/').length).toBe(before)
    } finally {
      vi.useRealTimers()
    }
  })

  it('a new orientation asks first when own prices exist, then follows the new pricing', async () => {
    let design = { ...LOTUS }
    let prices: HoneycombDesignPrice[] = [{ ...SMALL, price_override: '1499.00', price: '1499.00' }]
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const { calls } = mockApi(routes(LOTUS, [], {
      'GET /honeycomb/designs/4/': () => ({ body: design }),
      'GET /honeycomb/designs/4/prices/': () => ({ body: prices }),
      'PATCH /honeycomb/designs/4/': (c: Call) => {
        design = { ...design, ...(c.body as object) }
        prices = [{ ...SMALL, status: 'pricing', price_override: null, price: null, suggested_price: null }]
        return { body: design }
      },
    }))
    try {
      const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
      await user.selectOptions(await screen.findByLabelText('Orientation'), 'landscape')
      await user.click(screen.getByRole('button', { name: 'Save details' }))
      expect(confirm).toHaveBeenCalledWith(expect.stringContaining('own prices are cleared'))
      expect(await screen.findByText('Pricing… the table updates by itself.')).toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Re-price' })).toBeDisabled()
      expect(calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({ orient: 'landscape' })
    } finally {
      confirm.mockRestore()
    }
  })

  it('keeps following after a failed refresh, and says so', async () => {
    let reads = 0
    mockApi(routes(LOTUS, [], {
      'GET /honeycomb/designs/4/': () => {
        reads += 1
        if (reads === 2) return apiError(502, 'error', 'Bad gateway')
        return { body: reads >= 3 ? LOTUS : { ...LOTUS, status: 'preparing' } }
      },
    }))
    renderApp('/designs/honeycomb/4', { token: 't' })
    expect(await screen.findByText(/Could not refresh this page just now/, {}, { timeout: 8000 })).toBeInTheDocument()
    await waitFor(() => expect(reads).toBeGreaterThanOrEqual(3), { timeout: 12000 })
    await waitFor(() => expect(screen.queryByText(/Could not refresh/)).not.toBeInTheDocument())
  }, 20000)

  it('tunes a design to line art with its sliders, asking first when it is on sale (#368)', async () => {
    let design: HoneycombDesign = { ...LOTUS, published: true, settings: { detail: 4 } }
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const { calls } = mockApi(routes(LOTUS, [SMALL], {
      'GET /honeycomb/designs/4/': () => ({ body: design }),
      'PATCH /honeycomb/designs/4/': (c: Call) => {
        design = { ...design, ...(c.body as object), published: false }
        return { body: design }
      },
    }))
    try {
      const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
      const tune = await screen.findByRole('region', { name: 'Tune' })
      expect(await within(tune).findByRole('img', { name: '2D preview of the piece' })).toBeInTheDocument()
      // only the frames that offer the design's orientation
      expect(within(within(tune).getByLabelText('Frame')).getAllByRole('option').map((o) => o.textContent)).toEqual(['Small (rect)'])
      await user.selectOptions(within(tune).getByLabelText('Product'), 'line')
      const mesh = await within(tune).findByLabelText('Mesh')
      expect(within(tune).queryByLabelText('Detail')).not.toBeInTheDocument()
      expect(mesh).toHaveAttribute('min', '3.5')
      fireEvent.change(mesh, { target: { value: '5' } })
      await user.click(within(tune).getByRole('button', { name: 'Save settings' }))
      await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
      expect(confirm).toHaveBeenCalledWith(expect.stringContaining('price the design again'))
      expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({
        settings: { style: 'line', lines: 0.7, weight: 0.1, mesh: 5, zoom: 1, panx: 0, pany: 0 },
      })
    } finally {
      confirm.mockRestore()
    }
  })

  it('tunes black & white with its dark areas, and Reset goes back to the defaults', async () => {
    const { calls } = mockApi(routes(LOTUS, [SMALL], {
      'PATCH /honeycomb/designs/4/': (c: Call) => ({ body: { ...LOTUS, ...(c.body as object) } }),
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const tune = await screen.findByRole('region', { name: 'Tune' })
    const product = within(tune).getByLabelText('Product')
    expect(within(product).getAllByRole('option').map((o) => o.textContent))
      .toEqual(['Honeycomb (all black)', 'Black & white', 'Line art'])
    await user.selectOptions(product, 'duo')
    const dark = await within(tune).findByLabelText('Dark areas')
    expect(dark).toHaveValue('0.36')
    expect(within(tune).queryByLabelText('Mesh')).not.toBeInTheDocument()
    fireEvent.change(dark, { target: { value: '0.5' } })
    fireEvent.change(within(tune).getByLabelText('Contrast'), { target: { value: '1.8' } })
    await user.click(within(tune).getByRole('button', { name: 'Reset' }))
    expect(within(tune).getByLabelText('Contrast')).toHaveValue('1.5')
    fireEvent.change(within(tune).getByLabelText('Dark areas'), { target: { value: '0.5' } })
    await user.click(within(tune).getByRole('button', { name: 'Save settings' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({ settings: { style: 'duo', dark: 0.5, detail: 4 } })
  })

  it('offers 3D, and says so where this browser cannot draw it', async () => {
    mockApi(routes(LOTUS, [SMALL]))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const tune = await screen.findByRole('region', { name: 'Tune' })
    await within(tune).findByRole('img', { name: '2D preview of the piece' })
    await user.click(within(tune).getByRole('button', { name: '3D' }))
    expect(within(tune).getByText(/cannot draw 3D/)).toBeInTheDocument()  // jsdom has no WebGL
    expect(within(tune).getByRole('button', { name: 'Save settings' })).toBeDisabled() // nothing changed
  })

  it('says when no frame of the product offers the orientation, and offers no save', async () => {
    mockApi(routes(LOTUS, [SMALL], {
      'GET /store/honeycomb/options/?style=line': { body: { ...OPTIONS, frames: [OPTIONS.frames[1]] } }, // landscape only
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const tune = await screen.findByRole('region', { name: 'Tune' })
    await within(tune).findByRole('img', { name: '2D preview of the piece' })
    await user.selectOptions(within(tune).getByLabelText('Product'), 'line')
    expect(await within(tune).findByText(/No frame of this product offers the design/)).toBeInTheDocument()
    expect(within(tune).queryByRole('status')).not.toBeInTheDocument() // not an endless "Loading"
    expect(within(tune).getByRole('button', { name: 'Save settings' })).toBeDisabled()
  })

  it('says when the prepared artwork cannot be loaded', async () => {
    vi.mocked(loadPrepared).mockRejectedValueOnce(new Error('The prepared artwork could not be loaded. Please try again.'))
    mockApi(routes(LOTUS, [SMALL]))
    renderApp('/designs/honeycomb/4', { token: 't' })
    const tune = await screen.findByRole('region', { name: 'Tune' })
    expect(await within(tune).findByRole('alert')).toHaveTextContent('could not be loaded')
  })

  it('a new orientation asks first when the design has stock products', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const stocked = { ...SMALL, stock: { product: 40, sku: 'HCD-4-1', available: 2 } }
    const { calls } = mockApi(routes(LOTUS, [stocked]))
    try {
      const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
      const details = await screen.findByRole('form', { name: 'Details' })
      await user.selectOptions(within(details).getByLabelText('Orientation'), 'landscape')
      await user.click(within(details).getByRole('button', { name: 'Save details' }))
      expect(confirm).toHaveBeenCalledWith(expect.stringContaining('stock products are unlinked'))
      expect(calls.some((c) => c.method === 'PATCH')).toBe(false) // said no
    } finally {
      confirm.mockRestore()
    }
  })

  it('a name-only save sends no settings', async () => {
    const line: HoneycombDesign = { ...LOTUS, settings: { style: 'line', lines: 0.7, weight: 0.1, mesh: 4.5 } }
    const { calls } = mockApi(routes(line, [SMALL], {
      'PATCH /honeycomb/designs/4/': (c: Call) => ({ body: { ...line, ...(c.body as object) } }),
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const details = await screen.findByRole('form', { name: 'Details' })
    await user.clear(within(details).getByLabelText('Name'))
    await user.type(within(details).getByLabelText('Name'), 'Lotus bloom')
    await user.click(within(details).getByRole('button', { name: 'Save details' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ name: 'Lotus bloom', description: 'A soft lotus.', orient: 'portrait' })
  })

  it('keeps an inactive design off sale', async () => {
    mockApi(routes({ ...LOTUS, active: false }, [SMALL]))
    renderApp('/designs/honeycomb/4', { token: 't' })
    expect(await screen.findByRole('checkbox', { name: 'On sale in the store' })).toBeDisabled()
    expect(screen.getByText('Inactive: make it active to put it on sale.')).toBeInTheDocument()
  })

  it('shows a view-only user no edit controls', async () => {
    mockApi({ ...routes(LOTUS, [SMALL]), 'GET /me/': { body: HONEY_VIEWER } })
    renderApp('/designs/honeycomb/4', { token: 't' })
    await screen.findByRole('table', { name: 'Design prices' })
    expect(screen.queryByRole('button', { name: 'Upload artwork' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Re-price' })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Own price in Small')).not.toBeInTheDocument()
    expect(screen.getByRole('checkbox', { name: 'On sale in the store' })).toBeDisabled()
    // the preview, but no sliders and no save (#368)
    const tune = screen.getByRole('region', { name: 'Tune' })
    expect(await within(tune).findByRole('img', { name: '2D preview of the piece' })).toBeInTheDocument()
    expect(within(tune).queryByLabelText('Detail')).not.toBeInTheDocument()
    expect(within(tune).queryByRole('button', { name: 'Save settings' })).not.toBeInTheDocument()
  })
})

describe('ready-made designs in stock (#361)', () => {
  it('makes a stock product for a priced frame, then shows its stock and Plan a batch', async () => {
    const made = { ...SMALL, stock: { product: 40, sku: 'HCD-4-1', available: 0 },
      stand: { product: 41, sku: 'STAND-1-P', available: 3 } }
    let rows = [SMALL, LARGE]
    const { calls } = mockApi(routes(LOTUS, [], {
      'GET /honeycomb/designs/4/prices/': () => ({ body: rows }),
      'POST /honeycomb/designs/4/stock/': () => {
        rows = [made, LARGE]
        return { status: 201, body: rows }
      },
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Design prices' })
    const small = within(table).getByText('Small').closest('tr')!
    const large = within(table).getByText('Large').closest('tr')!
    expect(within(large).getByText('Printed to order')).toBeInTheDocument() // not priced: nothing to stock
    await user.click(within(small).getByRole('button', { name: /Make stock product/ }))
    expect(calls.find((c) => c.method === 'POST')?.body).toEqual({ frame: 1 })
    expect(await within(small).findByRole('link', { name: /Plan a batch/ })).toHaveAttribute('href', '/batches/new?product=40')
    expect(within(small).getByRole('link', { name: /of HCD-4-1 in stock/ })).toHaveAttribute('href', '/stock/40')
    expect(within(small).getByRole('link', { name: /desk stands in stock/ })).toHaveTextContent('3')
  })

  it('offers no Make stock product without add_product', async () => {
    mockApi({ ...routes(LOTUS, [SMALL]), 'GET /me/': { body: HONEY_ONLY } })
    renderApp('/designs/honeycomb/4', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Design prices' })
    expect(within(table).queryByRole('button', { name: /Make stock product/ })).not.toBeInTheDocument()
    expect(within(table).getByText('Printed to order')).toBeInTheDocument()
  })
})
