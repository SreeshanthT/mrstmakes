import { act, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { DesignSlice, Product } from '../../api/types'
import { apiError, mockApi, type Call } from '../../test/api'
import { OWNER, renderApp } from '../../test/render'
import { SLICE_POLL_MS } from './DesignPanel'

const LITHO: Product = {
  id: 5, sku: 'LITHO-STAR', name: 'Starry night', category: 'lithophane', tracking_level: 'unit', base_price: '0.00',
  reorder_level: 0, active: true, is_design: true, store_published: false, store_description: '',
  design_image_url: '/media/catalog/designs/5/art.png?token=g',
}
const slice = (over: Partial<DesignSlice> = {}): DesignSlice => ({
  id: 41, size: { id: 2, name: '10 x 15 cm', active: true }, status: 'ready', suggested_price: '349.00',
  price_override: null, price: '349.00', grams: '40.00', minutes: 150,
  sliced_3mf_url: '/media/catalog/designs/5/slices/2-1.gcode.3mf?token=g', failure_reason: '',
  updated_at: '2026-12-02T05:00:00Z', ...over,
})

function routes(product: Product, extra: Record<string, unknown> = {}) {
  return {
    'GET /me/': { body: OWNER },
    'GET /products/5/': { body: product },
    'GET /products/5/parts/': { body: [] },
    'GET /products/5/design-slices/': { body: [slice()] },
    ...extra,
  }
}

beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }))
afterEach(() => vi.useRealTimers())

describe('store design panel', () => {
  it('shows only on lithophane products', async () => {
    mockApi({ 'GET /me/': { body: OWNER }, 'GET /products/3/': { body: { ...LITHO, id: 3, sku: 'DINO', category: 'toy',
      tracking_level: 'batch', is_design: false } }, 'GET /products/3/parts/': { body: [] } })
    renderApp('/products/3', { token: 't' })
    await screen.findByRole('heading', { name: /DINO/ })
    expect(screen.queryByRole('region', { name: 'Store design' })).not.toBeInTheDocument()
  })

  it('shows the sizes with prices, costs and print files', async () => {
    mockApi(routes(LITHO))
    renderApp('/products/5', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Store design' })
    const table = await within(panel).findByRole('table', { name: 'Design sizes' })
    expect(await within(table).findByText('10 x 15 cm')).toBeInTheDocument() // rows come after the table
    expect(within(table).getByText('40.00')).toBeInTheDocument()
    expect(within(table).getByRole('link', { name: '.3mf for 10 x 15 cm' })).toBeInTheDocument()
    expect(within(panel).getByRole('img', { name: 'Starry night artwork' })).toBeInTheDocument()
  })

  it('hides costs when the API leaves them out', async () => {
    const noCosts: Partial<DesignSlice> = slice()
    delete noCosts.grams
    delete noCosts.minutes
    mockApi(routes(LITHO, { 'GET /products/5/design-slices/': { body: [noCosts] } }))
    renderApp('/products/5', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Design sizes' })
    expect(within(table).queryByRole('columnheader', { name: 'Filament (g)' })).not.toBeInTheDocument()
  })

  it('uploads artwork in two steps: link, PUT, confirm, then follows the new slicing', async () => {
    let confirmed = false
    const { calls } = mockApi(routes(LITHO, {
      'GET /products/5/design-slices/': () => ({ body: [confirmed ? slice({ status: 'slicing' }) : slice()] }),
      'POST /products/5/design-image/': { body: { ...LITHO, upload_url: '/media/catalog/designs/5/new.png?token=p' } },
      'PUT /media/catalog/designs/5/new.png': { status: 200 },
      'POST /products/5/design-image/confirm/': () => {
        confirmed = true
        return { body: LITHO }
      },
    }))
    const { user } = renderApp('/products/5', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Store design' })
    await within(panel).findByRole('link', { name: '.3mf for 10 x 15 cm' })
    await user.upload(within(panel).getByLabelText('New artwork'), new File(['art'], 'star.png', { type: 'image/png' }))
    await user.click(within(panel).getByRole('button', { name: 'Upload artwork' }))
    expect(await within(panel).findByText(/Artwork uploaded/)).toBeInTheDocument()
    const order = calls.filter((c) => c.method !== 'GET').map((c) => `${c.method} ${c.path}`)
    expect(order).toEqual(['POST /products/5/design-image/', 'PUT /media/catalog/designs/5/new.png',
      'POST /products/5/design-image/confirm/'])
    expect(calls.find((c) => c.path === '/products/5/design-image/')!.body).toEqual({ content_type: 'image/png' })
    expect(await within(panel).findByText(/Slicing… the table updates by itself/)).toBeInTheDocument()
  })

  it('slices at every size and follows the progress until ready', async () => {
    let reads = 0
    const { calls } = mockApi(routes(LITHO, {
      'POST /products/5/slice-design/': { status: 202, body: [slice({ status: 'slicing', price: null })] },
      // ready on the first read (nothing to follow), slicing after the button, then ready again
      'GET /products/5/design-slices/': () => ({ body: [reads++ === 0 || reads > 3 ? slice() : slice({ status: 'slicing' })] }),
    }))
    const { user } = renderApp('/products/5', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Store design' })
    await user.click(await within(panel).findByRole('button', { name: 'Slice at every size' }))
    expect(await within(panel).findByText(/Slicing… the table updates by itself/)).toBeInTheDocument()
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.path)).toEqual(['/products/5/slice-design/'])
    await act(() => vi.advanceTimersByTimeAsync(SLICE_POLL_MS * 3))
    await waitFor(() => expect(within(panel).queryByText(/Slicing…/)).not.toBeInTheDocument())
    const asked = calls.filter((c) => c.path === '/products/5/design-slices/').length
    await act(() => vi.advanceTimersByTimeAsync(SLICE_POLL_MS * 3))
    expect(calls.filter((c) => c.path === '/products/5/design-slices/')).toHaveLength(asked) // stopped
  })

  it('saves a price for one size and clears it again', async () => {
    const { calls } = mockApi(routes(LITHO, {
      'PATCH /products/5/design-slices/': (c: Call) => {
        const price = (c.body as { price_override: string | null }).price_override
        return { body: slice({ price_override: price, price: price ?? '349.00' }) }
      },
    }))
    const { user } = renderApp('/products/5', { token: 't' })
    const input = await screen.findByLabelText('Price for 10 x 15 cm')
    await user.type(input, '499')
    await user.click(screen.getByRole('button', { name: 'Save price for 10 x 15 cm' }))
    await user.click(await screen.findByRole('button', { name: 'Clear price for 10 x 15 cm' }))
    const patches = calls.filter((c) => c.method === 'PATCH').map((c) => c.body)
    expect(patches).toEqual([{ slice: 41, price_override: '499' }, { slice: 41, price_override: null }])
  })

  it('shows why a design cannot go on sale yet', async () => {
    mockApi(routes(LITHO, {
      'GET /products/5/design-slices/': { body: [] },
      'PATCH /products/5/': apiError(409, 'design_not_sliced', 'Slice the design at a size before showing it in the store.',
        { store_published: ['Slice it first (Slice at every size).'] }),
    }))
    const { user } = renderApp('/products/5', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Store design' })
    await user.click(within(panel).getByRole('checkbox', { name: 'On sale in the store' }))
    expect(await within(panel).findByRole('alert')).toHaveTextContent('Slice the design at a size')
  })

  it('is read-only without the right to change products', async () => {
    const perms = OWNER.permissions.filter((p) => p !== 'catalog.change_product')
    mockApi(routes(LITHO, { 'GET /me/': { body: { ...OWNER, is_superuser: false, permissions: perms } } }))
    renderApp('/products/5', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Store design' })
    await within(panel).findByRole('table', { name: 'Design sizes' })
    expect(within(panel).queryByRole('button', { name: 'Slice at every size' })).not.toBeInTheDocument()
    expect(within(panel).queryByLabelText('New artwork')).not.toBeInTheDocument()
    expect(within(panel).getByRole('checkbox', { name: 'On sale in the store' })).toBeDisabled()
  })

  it('shows why a price was refused', async () => {
    mockApi(routes(LITHO, {
      'PATCH /products/5/design-slices/': apiError(400, 'validation_error', 'Some fields are not valid.',
        { price_override: ['Ensure this value is greater than or equal to 1.'] }),
    }))
    const { user } = renderApp('/products/5', { token: 't' })
    const input = await screen.findByLabelText('Price for 10 x 15 cm')
    await user.type(input, '0')
    await user.click(screen.getByRole('button', { name: 'Save price for 10 x 15 cm' }))
    expect(await screen.findByText('Ensure this value is greater than or equal to 1.')).toBeInTheDocument()
    expect(input).toHaveAttribute('aria-invalid', 'true')
  })

  it('asks before a design with artwork stops being one', async () => {
    const { calls } = mockApi(routes(LITHO, { 'PATCH /products/5/': { body: { ...LITHO, is_design: false } } }))
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    const { user } = renderApp('/products/5', { token: 't' })
    const panel = await screen.findByRole('region', { name: 'Store design' })
    const toggle = within(panel).getByRole('checkbox', { name: /Ready-made design/ })
    await user.click(toggle)
    expect(calls.filter((c) => c.method === 'PATCH')).toHaveLength(0) // said no: nothing sent
    await user.click(toggle)
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH').map((c) => c.body)).toEqual([{ is_design: false }]))
    expect(confirm).toHaveBeenCalledTimes(2)
    confirm.mockRestore()
  })
})

describe('lithophane designs in stock (#362)', () => {
  it('makes a stock product for a ready size, then shows its stock and Plan a batch', async () => {
    let rows = [slice()]
    const { calls } = mockApi(routes(LITHO, {
      'GET /products/5/design-slices/': () => ({ body: rows }),
      'POST /products/5/design-slices/stock/': () => {
        rows = [slice({ stock: { product: 60, sku: 'LITHO-STAR-2', available: 0 } })]
        return { status: 201, body: rows }
      },
    }))
    const { user } = renderApp('/products/5', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Design sizes' })
    await user.click(await within(table).findByRole('button', { name: /Make stock product/ }))
    expect(calls.find((c) => c.method === 'POST' && c.path.endsWith('/stock/'))?.body).toEqual({ slice: 41 })
    expect(await within(table).findByRole('link', { name: /Plan a batch/ })).toHaveAttribute('href', '/batches/new?product=60')
    expect(within(table).getByRole('link', { name: /of LITHO-STAR-2 in stock/ })).toHaveAttribute('href', '/stock/60')
  })

  it('says printed to order for a size not ready', async () => {
    mockApi(routes(LITHO, { 'GET /products/5/design-slices/': { body: [slice({ status: 'failed' })] } }))
    renderApp('/products/5', { token: 't' })
    const table = await screen.findByRole('table', { name: 'Design sizes' })
    expect(await within(table).findByText('Printed to order')).toBeInTheDocument()
  })
})
