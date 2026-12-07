import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import type { HoneycombDesign, HoneycombDesignPrice } from '../../api/types'
import { apiError, mockApi, page, type Call } from '../../test/api'
import { OWNER, renderApp } from '../../test/render'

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
    expect(await screen.findByRole('alert')).toHaveTextContent('not priced at any frame')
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

  it('sets a design to line art with its settings, asking first when it is on sale', async () => {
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
      await user.selectOptions(await screen.findByLabelText('Style'), 'line')
      await user.clear(screen.getByLabelText('Mesh (mm)'))
      await user.type(screen.getByLabelText('Mesh (mm)'), '5')
      await user.click(screen.getByRole('button', { name: 'Save details' }))
      await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
      expect(confirm).toHaveBeenCalledWith(expect.stringContaining('style'))
      expect(calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({
        settings: { detail: 4, style: 'line', lines: 0.7, weight: 0.1, mesh: 5 },
      })
    } finally {
      confirm.mockRestore()
    }
  })

  it('sets a design to black & white with its dark areas, refusing one out of range', async () => {
    let design: HoneycombDesign = { ...LOTUS, settings: { detail: 4 } }
    const { calls } = mockApi(routes(LOTUS, [SMALL], {
      'GET /honeycomb/designs/4/': () => ({ body: design }),
      'PATCH /honeycomb/designs/4/': (c: Call) => {
        design = { ...design, ...(c.body as object) }
        return { body: design }
      },
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const style = await screen.findByLabelText('Style')
    expect(within(style).getAllByRole('option').map((o) => o.textContent))
      .toEqual(['Honeycomb (all black)', 'Black & white', 'Line art'])
    await user.selectOptions(style, 'duo')
    expect(screen.queryByLabelText('Mesh (mm)')).not.toBeInTheDocument()
    const dark = screen.getByLabelText('Dark areas')
    expect(dark).toHaveValue(0.36)
    await user.clear(dark)
    await user.type(dark, '0.9')
    expect(screen.getByText('From 0.15 to 0.6.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save details' })).toBeDisabled()
    await user.clear(dark)
    await user.type(dark, '0.5')
    await user.click(screen.getByRole('button', { name: 'Save details' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toMatchObject({ settings: { detail: 4, style: 'duo', dark: 0.5 } })
  })

  it('refuses an empty or out-of-range line setting, and a name-only save sends no settings', async () => {
    const line: HoneycombDesign = { ...LOTUS, settings: { style: 'line', lines: 0.7, weight: 0.1, mesh: 4.5 } }
    const { calls } = mockApi(routes(line, [SMALL], {
      'PATCH /honeycomb/designs/4/': (c: Call) => ({ body: { ...line, ...(c.body as object) } }),
    }))
    const { user } = renderApp('/designs/honeycomb/4', { token: 't' })
    const mesh = await screen.findByLabelText('Mesh (mm)')
    await user.clear(mesh)
    expect(screen.getByRole('button', { name: 'Save details' })).toBeDisabled()
    await user.type(mesh, '10')
    expect(screen.getByText('From 3.5 to 6.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Save details' })).toBeDisabled()
    await user.clear(mesh)
    await user.type(mesh, '4.5')
    await user.clear(screen.getByLabelText('Name'))
    await user.type(screen.getByLabelText('Name'), 'Lotus bloom')
    await user.click(screen.getByRole('button', { name: 'Save details' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).not.toHaveProperty('settings')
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
