import { screen, waitFor, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import type { Product } from '../../api/types'
import { mockApi, type Call } from '../../test/api'
import { OWNER, PRODUCTION, PRODUCTION_PERMS, renderApp } from '../../test/render'

const STAND: Product = {
  id: 8, sku: 'STAND-M', name: 'Desk stand', category: 'accessory', tracking_level: 'batch', base_price: '0.00',
  reorder_level: 0, active: true, store_description: '', specs: [{ label: 'Size', value: '130 x 60 mm' }],
  images: [{ id: 1, url: '/media/a.png', alt: 'Front', sort_order: 0 }, { id: 2, url: '/media/b.png', alt: '', sort_order: 0 }],
  process_profile: null, filament_profile: null, filament_material: 'PLA', filament_colour: 'Black', units_per_plate: 4,
  weight_g: '20.00', print_minutes: 45, stl_url: null, sliced_3mf_url: '/media/s.3mf', estimated_price: '219.00',
}

const routes = (extra = {}) => ({
  'GET /me/': { body: OWNER },
  'GET /products/8/': { body: STAND },
  'GET /products/8/parts/': { body: [] },
  'GET /slicer-profiles/': { body: [] },
  ...extra,
})

describe('a stocked product’s details and print configuration', () => {
  it('shows the photos, specs and print figures, and saves the configuration', async () => {
    const { calls } = mockApi(routes({
      'PATCH /products/8/': (c: Call) => ({ body: { ...STAND, ...(c.body as object) } }),
      'PATCH /products/8/images/1/': { body: STAND },
      'PATCH /products/8/images/2/': { body: STAND },
      'DELETE /products/8/images/2/': { body: { ...STAND, images: [STAND.images![0]] } },
    }))
    const { user } = renderApp('/products/8', { token: 't' })
    const photos = await screen.findByRole('region', { name: 'Photos' })
    expect(within(photos).getAllByRole('img')).toHaveLength(2)
    const config = screen.getByRole('form', { name: 'Print configuration' })
    expect(config).toHaveTextContent('20 g · 45 min')
    expect(config).toHaveTextContent('₹219.00')
    expect(within(config).getByRole('link', { name: 'Download' })).toHaveAttribute('href', '/media/s.3mf')
    await user.clear(within(config).getByLabelText('Units per plate'))
    await user.type(within(config).getByLabelText('Units per plate'), '6')
    await user.click(within(config).getByRole('button', { name: 'Save print configuration' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PATCH')).toBe(true))
    expect(calls.find((c) => c.method === 'PATCH')!.body).toEqual({ units_per_plate: 6 })  // only what changed
    // both photos at the same position: moving the second earlier numbers them 1, 2 in the new order
    const before = calls.length
    await user.click(within(photos).getByRole('button', { name: 'Earlier photo 2' }))
    await waitFor(() => expect(calls.filter((c) => c.method === 'PATCH').length).toBeGreaterThan(1))
    expect(calls.slice(before).filter((c) => c.method === 'PATCH').map((c) => [c.path, c.body])).toEqual([
      ['/products/8/images/2/', { sort_order: 1 }], ['/products/8/images/1/', { sort_order: 2 }]])
    await user.click(within(photos).getByRole('button', { name: 'Remove photo 2' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'DELETE')).toBe(true))
    const specs = screen.getByRole('form', { name: 'Description and specs' })
    expect(within(specs).getByLabelText('Spec 1 value')).toHaveValue('130 x 60 mm')
  })

  it('shows no price and no edit controls to a role without them', async () => {
    // Production without the right to change products or see costs
    const viewer = { ...PRODUCTION, permissions: PRODUCTION_PERMS.filter((p) => p !== 'catalog.change_product' && p !== 'core.view_costs') }
    mockApi({ ...routes(), 'GET /me/': { body: viewer }, 'GET /products/8/': { body: { ...STAND, estimated_price: null } } })
    renderApp('/products/8', { token: 't' })
    const config = await screen.findByRole('form', { name: 'Print configuration' })
    expect(config).not.toHaveTextContent('Estimated price')
    expect(within(config).queryByRole('button', { name: 'Save print configuration' })).not.toBeInTheDocument()
    expect(screen.queryByText('Add a photo')).not.toBeInTheDocument()
  })
})
